"""In-memory analysis boundary. No file access, CLI or report publication."""

from collections import defaultdict
from fractions import Fraction
from hashlib import sha256

from .annotation import replay
from .contract import loads
from .contract.schema import validator
from .exchange import _ReplayChecks, require
from .metrics.core import group, rounded
from .metrics.scopes import study
from .metrics.view import _project
from .metrics.weighted import WEIGHTED, recover_weighted
from .planner import encode
from .storage.manifest import manifest


def verified_view(payloads, expected_plan, expected_manifest):
    """Inputs are snapshot bytes excluding manifest.sha256 and independent digests."""
    require(expected_plan and expected_manifest, "anchor_missing")
    files = dict(payloads)
    require(all(type(v) is bytes for v in files.values()), "invalid_argument")
    require(sha256(manifest(files)).hexdigest() == expected_manifest, "integrity_error")
    require("dataset.json" in files and "plan.json" in files, "invalid_state")
    require(sha256(files["plan.json"]).hexdigest() == expected_plan, "anchor_mismatch")
    proofs = _ReplayChecks()
    anchor = replay(files, expected_plan, proofs=proofs)
    data = proofs.fresh("Dataset", files["dataset.json"])
    require(data["bundle_state"] == "frozen" and not data["pending_items"], "invalid_state")
    return anchor, _project(data)


def _check_metric(row, basis, *, nonadditive=False):
    n, d, v = (row[k] for k in ("numerator", "denominator", "value"))
    require(row["details_ref"] == "details.csv" and row["interval"] is None, "invalid_state")
    require((v is not None) == (row["status"] in ("measured", "confirmed_only")), "invalid_state")
    if v is None:
        require(row["reason_codes"], "invalid_state")
    if row["eligible_count"] is not None:
        require(row["known_count"] + row["unknown_count"] == row["eligible_count"], "invalid_state")
    low, high = row["lower_bound"], row["upper_bound"]
    require((low is None and high is None) or
            (low is not None and high is not None and low <= high
             and not row["unknown_applicability_count"]), "invalid_state")
    for x in (low, high, row["conditional_value"], v if row["unit"] != "count" else None):
        require(x is None or 0 <= x <= 1 and x == rounded(x), "invalid_state")
    if row["unit"] == "count":
        require(d is None and (v is None or type(v) is int and v == n and v >= 0), "invalid_state")
    elif row["unit"] == "ratio" and not nonadditive:
        require(d is None or d >= 0 and (n is None or 0 <= n <= d), "invalid_state")
        if basis is not None:
            basis.check_result(row)
        elif v is not None:
            require(d and v == rounded(Fraction(n) / Fraction(d)), "invalid_state")


def validate_records(records, gates, *, view=None, complete=False):
    """Validate the five frozen definitions, numeric closure and local identities."""
    schemas = {k: validator(k) for k in (
        "ReportGroup", "MetricResult", "ReportDetail", "ReportIssue", "GateResult")}

    if complete:
        from .metrics.groups import basis as recover, schedule
        from .metrics.statistics import DESIGN
        from .report_checks import flat_check, verify_graph
        scopes = schedule(view)
        verify_graph(view, records, gates, scopes)
        detail_check = flat_check(schemas["ReportDetail"])

    def check(kind, obj):
        if complete and kind == "ReportDetail":
            detail_check(obj)
            return
        require(schemas[kind].is_valid(obj) and loads(encode(obj)) == obj, "invalid_schema")

    ids = {r.gid for r in records}
    require(len(ids) == len(records), "duplicate_key")
    for r in records:
        g = r.scope
        check("ReportGroup", g)
        keys = g["group_keys"]
        parents = g["member_group_ids"]
        require(len(set(keys)) == len(keys) == len(g["group_values"]) and
                set(parents) <= ids - {r.gid} and
                g == group(g["group_type"], g["slot_ids"], keys, g["group_values"], parents),
                "invalid_scope")
        seen, summaries = set(), set()
        contributions = defaultdict(list)
        weighted_details = defaultdict(list)
        require(r.gid == g["group_id"], "invalid_scope")
        macro = complete and g["group_type"] == "macro"
        if not macro and (view is None or r._weighted):
            require(set(r._weighted) == set(WEIGHTED).intersection(r.metrics), "invalid_scope")
        for d in r.details:
            check("ReportDetail", d)
            key = d["metric_id"], d["unit_type"], tuple(d["unit_ids"]), d["role"]
            require(key not in seen and key[0] in r.metrics and d["group_id"] == r.gid,
                    "invalid_scope")
            seen.add(key)
            if key[0] in WEIGHTED and d["role"] != "aggregate":
                weighted_details[key[0]].append(d)
            else:
                require("outside_d30" not in d["reason_codes"], "invalid_state")
            if d["role"] == "included":
                contributions[key[0]].append(d)
            if d["role"] != "included":
                require(d["denominator"] is None and d["numerator"] is None, "invalid_state")
            if d["role"] == "aggregate":
                require(key[0] not in summaries and d["value"] == r.metrics[key[0]]["value"],
                        "invalid_state")
                if key[0] in WEIGHTED:
                    require(d["unit_type"] == "summary" and d["unit_ids"] == [r.gid]
                            and d["weight"] is None and not d["reason_codes"]
                            and d["label"] == r.metrics[key[0]]["status"], "invalid_state")
                summaries.add(key[0])
            if d["denominator"] is not None:
                require(d["denominator"] >= 0 and (d["numerator"] is None or
                        0 <= d["numerator"] <= d["denominator"]), "invalid_state")
        require(summaries == r.metrics.keys(), "invalid_scope")
        for name, row in r.metrics.items():
            check("MetricResult", row)
            require(row["group_id"] == r.gid and row["metric_id"] == name, "invalid_scope")
            basis = None
            if name in WEIGHTED and not macro:
                basis = (recover(view, g, name, scopes) if complete else
                         recover_weighted(view, g, name) if view is not None
                         else r._weighted[name])
                require(basis.gid == r.gid and basis.name == name and row["unit"] == "ratio",
                        "invalid_scope")
                basis.check_details(weighted_details[name])
            else:
                require("outside_d30" not in row["reason_codes"], "invalid_state")
            if complete:
                codes = row["reason_codes"]
                require((DESIGN in codes) == (row["interval"] is None), "invalid_state")
                row = dict(row, interval=None, reason_codes=[c for c in codes if c != DESIGN])
            _check_metric(row, basis, nonadditive=macro or complete and name.startswith("stability."))
            if macro:
                continue
            if name.startswith("stability.") or name == "citation.quality_summary":
                continue
            parts = contributions[name]
            require(len(parts) == row["eligible_count"], "invalid_state")
            if basis is not None:
                # Exact parts and totals above include values absent on the wire.
                # A null numerator alone cannot identify an unknown decision.
                continue
            missing = sum(p["numerator"] is None for p in parts)
            require(missing == row["unknown_count"], "invalid_state")
            for field in ("numerator", "denominator"):
                if row[field] is not None:
                    total = sum(Fraction(p[field] or 0) for p in parts)
                    require(total == row[field], "invalid_state")
        require(len({encode(i) for i in r.issues}) == len(r.issues), "duplicate_key")
        for issue in r.issues:
            check("ReportIssue", issue)
            require(issue["group_id"] == r.gid and issue["metric_id"] in r.metrics, "invalid_scope")
            if issue["code"] == "outside_d30":
                require("outside_d30" in r.metrics[issue["metric_id"]]["reason_codes"]
                        and issue["object_id"] == r.gid and issue["object_type"] == "group",
                        "invalid_state")
    seen = set()
    for gate in gates:
        check("GateResult", gate)
        key = gate["group_id"], gate["risk_rule_id"]
        require(key[0] in ids and key not in seen, "invalid_scope")
        seen.add(key)


def score(payloads, expected_plan, expected_manifest):
    anchor, view = verified_view(payloads, expected_plan, expected_manifest)
    records, gates = study(view)
    validate_records(records, gates, view=view)
    return anchor, records, gates
