"""Derive the entire group graph from one replayed Plan and its selected Runs."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from ..exchange import digest, require
from .core import Records, group, rounded
from .dimensions import overdue
from .risk import gate
from .scopes import measures
from .statistics import intervals, repeated, windows
from .view import index
from .weighted import WEIGHTED, appearance_basis, demand_basis, WV

REPEAT = ("core_query_id", "query_id", "query_version", "condition_id", "window_id")
STRATUM = ("condition_id", "window_id", "query_class", "query_version",
           "target_entity_id", "target_entity_version", "language", "market")
VARY = {"condition_id", "window_id", "window_start", "window_end"}
UNKNOWN = {"", "unknown", "unspecified", "未知", "n/a"}


def partition(samples, key):
    buckets = defaultdict(list)
    for sample in samples:
        buckets[key(sample)].append(sample)
    return buckets


def core(s):
    return s.query["core_query_id"]


def signature(s, conditions):
    c = conditions[s.slot["condition_id"]]
    if (s.run.get("configuration_deviation") is not None
            or any(v is None or isinstance(v, str) and v.strip().casefold() in UNKNOWN
                   for k, v in c.items() if k not in VARY)
            or any(v["kind"] != "not_applicable" for v in c["uncertainty_reasons"].values())
            or s.slot["expected_facts_state"] == "unknown"
            or any(v["kind"] != "not_applicable" for v in s.slot["uncertainty_reasons"].values())):
        return None
    fixed = tuple(sorted((k, v) for k, v in c.items() if k not in VARY | {"uncertainty_reasons"}))
    return (fixed, s.slot["query_version"], tuple(sorted(s.slot["gold_snapshot_ids"])),
            s.slot["target_source_set_id"], s.slot["risk_rule_id"])


def common(samples, conditions):
    values = {signature(s, conditions) for s in samples}
    return next(iter(values)) if len(values) == 1 else None


@dataclass
class Scope:
    spec: dict
    samples: tuple
    rule: str | None
    mixed: bool
    child: bool


def schedule(view):
    conditions = index(view.plan["conditions"], "condition_id")
    require(tuple(view.plan["analysis_policy"]["group_keys"]) == REPEAT, "invalid_scope")
    scopes = {}

    def add(kind, members, keys=(), values=(), parents=(), child=False):
        members = tuple(members)
        spec = group(kind, [s.slot["slot_id"] for s in members], keys, values, parents)
        gid = spec["group_id"]
        require(gid not in scopes, "duplicate_key")
        rules = partition(members, lambda s: s.slot["risk_rule_id"])
        mixed = len(rules) > 1
        scopes[gid] = Scope(spec, members, None if mixed else next(iter(rules), None), mixed, child)
        if mixed:
            for rule, subset in rules.items():
                add(kind, subset, [*keys, "risk_rule_id"], [*values, rule or "(unconfigured)"],
                    [gid], True)
        return gid

    def window(s):
        return conditions[s.slot["condition_id"]]["window_id"]

    def repeat(s):
        return core(s), s.slot["query_id"], s.slot["query_version"], s.slot["condition_id"], window(s)

    def stratum(s):
        # Do not expose free-form market/language fields in the group catalog.
        return (s.slot["condition_id"], window(s), *(s.query[k] for k in STRATUM[2:6]),
                *(digest(s.query[k].encode()) if s.query[k] else "(unknown)" for k in STRATUM[6:]))

    add("study", view.samples)
    add("governance", (), ["study_id"], [view.plan["study_id"]])
    repetitions = {}
    for values, members in partition(view.samples, repeat).items():
        repetitions[values] = add("repeat", members, REPEAT, values)
    for fields, subset in partition(view.samples, stratum).items():
        ids = []
        for cid, members in partition(subset, core).items():
            refs = {repetitions[repeat(s)] for s in members}
            ids.append(add("core_query", members, ("core_query_id", *STRATUM), (cid, *fields), refs))
        add("macro", subset, STRATUM, fields, ids)
    for identity, members in partition(view.samples, lambda s: repeat(s)[:2]).items():
        # Keep one planned sequence when a condition changes between windows,
        # so a change cannot silently shorten the series. Parallel arms get
        # separate sequences, with no pooling of distinct modes in a window.
        parallel = any(len({s.slot["condition_id"] for s in batch}) > 1
                       for batch in partition(members, window).values())
        def arm(s):
            c = conditions[s.slot["condition_id"]]
            return tuple(sorted((k, v) for k, v in c.items()
                                if k not in VARY | {"uncertainty_reasons"}))
        for subset in partition(members, arm if parallel else lambda s: None).values():
            refs = {repetitions[repeat(s)] for s in subset}
            add("temporal", subset, REPEAT[:2], identity, refs)
    return scopes


def basis(view, spec, name, scopes):
    entry = scopes.get(spec["group_id"])
    require(entry and entry.spec == spec, "invalid_scope")
    if name == WV:
        return appearance_basis(spec["group_id"], entry.samples, view.plan["analysis_policy"])
    return demand_basis(spec["group_id"], view, entry.samples)


def _ratio(view, row, spec, scopes):
    if row["status"] not in ("measured", "confirmed_only"):
        return None
    name = row["metric_id"]
    if name in WEIGHTED:
        n, d, _, _, unknown = basis(view, spec, name, scopes).totals()
        require(not unknown and d, "invalid_state")
    else:
        n, d = row["numerator"], row["denominator"]
    return Fraction(n) / Fraction(d)


def macro(out, view, scopes, sources, conditions, needed=None):
    # Core estimates are equally weighted only inside this frozen stratum.
    verified = {src.gid: all(signature(s, conditions) is not None
                             for s in scopes[src.gid].samples) for src in sources}
    for name, first in sources[0].metrics.items():
        if first["unit"] != "ratio" or needed is not None and name not in needed:
            continue
        values, reasons = [], set()
        confirmed = False
        for source in sources:
            row = source.metrics[name]
            rate = _ratio(view, row, source.scope, scopes)
            confirmed |= row["status"] == "confirmed_only"
            cid = source.scope["group_values"][0]
            if not verified[source.gid]:
                reasons.add("incomparable")
                out.detail(name, "core_query", cid, row["status"], "excluded", reason="incomparable")
            elif rate is None:
                reasons.add("missing_core")
                out.detail(name, "core_query", cid, row["status"], "excluded", reason="missing_core")
            else:
                values.append(rate)
                out.detail(name, "core_query", cid, row["status"], "included",
                           weight=1, value=rounded(rate))
        missing = len(sources) - len(values)
        mean = sum(values) / len(values) if values else None
        status = "confirmed_only" if confirmed else "measured"
        if missing:
            status = ("not_applicable" if all(r.metrics[name]["status"] == "not_applicable"
                                               for r in sources) else "unknown")
        out.finish(name, status, None if missing else rounded(mean), eligible=len(sources),
                   unknown=missing, conditional=mean if missing else None, reasons=reasons)


def core_sources(entry, records, scopes):
    if not entry.child:
        return [records[k] for k in entry.spec["member_group_ids"]]
    parent = scopes[entry.spec["member_group_ids"][0]]
    selected = set(entry.spec["slot_ids"])
    sources = []
    for gid in parent.spec["member_group_ids"]:
        source = scopes[gid]
        if not selected.intersection(source.spec["slot_ids"]):
            continue
        if source.mixed:
            # Risk-only core records carry only the metrics required by this rule.
            source = next(v for v in scopes.values() if v.child and v.rule == entry.rule
                          and v.spec["member_group_ids"] == [gid])
        sources.append(records[source.spec["group_id"]])
    return sources


def select(out, names):
    out.metrics = {k: v for k, v in out.metrics.items() if k in names}
    out._weighted = {k: v for k, v in out._weighted.items() if k in names}
    out.details = [d for d in out.details if d["metric_id"] in names]
    out.issues = [i for i in out.issues if i["metric_id"] in names]


def sequence(view, scopes, records):
    rules = index(view.plan["risk_rules"], "risk_rule_id")
    conditions = index(view.plan["conditions"], "condition_id")

    size = 0
    for gid, entry in scopes.items():
        spec, members = entry.spec, entry.samples
        kind = spec["group_type"]
        out = Records(spec)
        rule = rules.get(entry.rule)
        needed = set(rule["applicable_metrics"]) if rule else set()
        comparable = common(members, conditions) is not None
        if kind == "governance":
            overdue(out, view)
        elif kind == "macro":
            macro(out, view, scopes, core_sources(entry, records, scopes), conditions,
                  needed if entry.child else None)
        elif kind == "temporal":
            buckets = partition(members, lambda s: conditions[s.slot["condition_id"]]["window_id"])
            series = []
            for wid, samples in sorted(buckets.items()):
                ids = {s.slot["condition_id"] for s in samples}
                sig = common(samples, conditions) if len(ids) == 1 else None
                series.append((wid, sig, samples))
            if comparable and any(not m.startswith("stability.") for m in needed):
                out = measures(view, members, spec)
                select(out, needed)
            windows(out, series)
        else:
            out = measures(view, members, spec)
            if kind == "repeat":
                repeated(out, members, comparable=all(signature(s, conditions) is not None
                                                       for s in members))
        if entry.child:
            select(out, needed)
        decision = None
        if not entry.mixed and kind != "governance":
            decision = gate(out, members, view.gold, rule)
        out.issues = list({tuple(i.items()): i for i in out.issues}.values())
        intervals(out, view.plan["analysis_policy"], members, conditions, comparable)

        # Each CSV detail necessarily contains the 67-byte group ID and 10 commas.
        size += len(out.details)
        require(size * 77 <= 32 * 1024**2, "resource_limit")
        yield out, decision


def calculate(view):
    records, gates = {}, []
    for out, decision in sequence(view, schedule(view), records):
        records[out.gid] = out
        if decision:
            gates.append(decision)
    return list(records.values()), gates
