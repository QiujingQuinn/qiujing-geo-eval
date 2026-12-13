"""D31. Recover exact weighted measures from the selected view, never from nulls."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ..validation.diagnostics import Failure
from .core import group, rounded

WV = "visibility.weighted_visibility"
QC = "coverage.query_coverage"
WEIGHTED = (WV, QC)


def _verify(condition):
    if not condition:
        raise Failure("invalid_state")


def _wire(value, codes):
    """Independent D30 check using integers. Return the expected exact value.

    Order >= -64 and at most 64 significant digits imply at most 127
    fractional places. Only orders below 128 are legal. After scaling,
    the candidate integer has at most 255 digits. Stripping position zeros
    also covers D30's plain integer exception. Never expand a long input.
    """
    if value is None or not value:
        return value
    if Fraction(1, 10**64) <= value < 10**128:
        scaled = value * 10**127
        if scaled.denominator == 1 and len(str(scaled.numerator).rstrip("0")) <= 64:
            return value
    if "outside_d30" not in codes:
        codes.append("outside_d30")
    return None


@dataclass(frozen=True)
class Part:
    identity: str
    label: str
    numerator: Fraction | None
    denominator: Fraction
    weight: Fraction | None
    ceiling: Fraction


@dataclass(frozen=True)
class Basis:
    gid: str
    name: str
    parts: tuple
    uncertain: tuple = ()
    excluded: tuple = ()

    @property
    def kind(self):
        return "run" if self.name == WV else "core_query"

    def totals(self):
        positive = total = missing = maximum = Fraction()
        unknown = 0
        for part in self.parts:
            total += part.denominator
            if part.numerator is None:
                unknown += 1
                missing += part.denominator
                maximum += part.ceiling
            else:
                positive += part.numerator
        return positive, total, missing, maximum, unknown

    def check_tally(self, tally):
        # Called before projecting the exact accumulator to report numbers.
        _verify((tally.n, tally.d, tally.unresolved, tally.maximum, tally.unknown)
                == self.totals())
        _verify(tally.size == len(self.parts) and tally.uncertain == len(self.uncertain))

    def check_part(self, position, kind, identity, label, n, d, weight, ceiling):
        _verify(position < len(self.parts) and kind == self.kind)
        _verify(self.parts[position] == Part(identity, label, n, d, weight, d * ceiling))

    def check_result(self, row):
        n, d, missing, maximum, unknown = self.totals()
        size = len(self.parts)
        known = d - missing
        reasons = {why for _, _, why in self.uncertain}
        if unknown:
            reasons.add("unknown_label")
        low = high = conditional = value = None
        if self.uncertain:
            status = "unknown"
            reasons.add("uncertain_population")
            conditional = n / known if known else None
            n = d = None
        elif not d:
            status = "not_applicable"
            reasons.add("empty_denominator")
        elif unknown:
            status = "unknown"
            low, high = n / d, (n + maximum) / d
            conditional = n / known if known else None
            n = None
        else:
            status = "measured"
            value = n / d
        codes = sorted(reasons)
        fields = dict(unit="ratio", status=status, value=rounded(value),
                      numerator=_wire(n, codes), denominator=_wire(d, codes),
                      lower_bound=rounded(low), upper_bound=rounded(high),
                      conditional_value=rounded(conditional), eligible_count=size,
                      known_count=size-unknown, unknown_count=unknown,
                      unknown_applicability_count=len(self.uncertain), reason_codes=codes)
        _verify(all(row[k] == v for k, v in fields.items()))

    def check_details(self, details):
        # Each tuple is (label, numerator, denominator, weight, value, codes).
        expected = {}
        for p in self.parts:
            codes = ["unknown_label"] if p.numerator is None else []
            expected[self.kind, p.identity, "included"] = (
                p.label, _wire(p.numerator, codes), _wire(p.denominator, codes),
                _wire(p.weight, codes), None, codes)
        for kind, identity, why in self.uncertain:
            expected[kind, identity, "unknown_applicability"] = (
                why, None, None, None, None, [why])
        for identity, status in self.excluded:
            expected["run", identity, "excluded"] = (
                status, None, None, None, None, ["invalid_run"])
        for why, count in Counter(x[2] for x in self.uncertain).items():
            expected["summary", why, "diagnostic"] = (
                "omitted_count", None, None, None, count, [])
        size = len(self.parts)
        known = sum(p.numerator is not None for p in self.parts)
        if known < size:
            expected["group", self.gid, "diagnostic"] = (
                "known_coverage", None, None, None, rounded(Fraction(known, size)), [])
        for d in details:
            _verify(len(d["unit_ids"]) == 1)
            key = d["unit_type"], d["unit_ids"][0], d["role"]
            _verify(expected.pop(key, None) == (
                d["label"], d["numerator"], d["denominator"], d["weight"],
                d["value"], d["reason_codes"]))
        _verify(not expected)


def appearance_basis(gid, samples, policy):
    weights = {key: Fraction(Decimal(value))
               for key, value in policy["appearance_weights"].items()}
    parts, excluded = [], []
    for s in samples:
        if not s.valid:
            excluded.append((s.rid, s.run["run_status"]))
            continue
        label = s.annotation["appearance"]
        parts.append(Part(s.rid, label, weights.get(label), Fraction(1),
                          None, weights["substantive"]))
    return Basis(gid, WV, tuple(parts), excluded=tuple(excluded))


def demand_basis(gid, view, samples):
    selected = {s.slot["slot_id"] for s in samples}
    inside, outside = set(), set()
    for s in view.samples:
        cores = inside if s.slot["slot_id"] in selected else outside
        cores.add(s.query["core_query_id"])
    decisions = {a["core_query_id"]: a["achieved"] for a in view.data["demand_assessments"]}
    parts, uncertain = [], []
    if view.plan["demand_population_state"] == "unknown":
        uncertain.append(("group", gid, "demand_population_unknown"))
    for rule in view.plan["demand_rules"]:
        core = rule["core_query_id"]
        if outside and core not in inside:
            continue
        if core in outside:
            uncertain.append(("core_query", core, "shared_demand_scope"))
            continue
        weight = Fraction(Decimal(rule["weight"]))
        label = decisions[core]
        part = {"yes": weight, "no": Fraction(), "unknown": None}[label]
        parts.append(Part(core, label, part, weight, weight, weight))
    return Basis(gid, QC, tuple(parts), tuple(uncertain))


def recover_weighted(view, scope, name):
    """Reconstruct additive contributions from a verified view and Plan scope."""
    if scope["group_type"] != "study":
        from .groups import basis, schedule

        _verify(scope["group_type"] in {"repeat", "core_query", "temporal"} and name in WEIGHTED)
        return basis(view, scope, name, schedule(view))
    all_slots = [s.slot["slot_id"] for s in view.samples]
    parent = group("study", all_slots)
    samples = view.samples
    if scope != parent:
        _verify(scope["group_keys"] == ["risk_rule_id"] and len(scope["group_values"]) == 1)
        rule = scope["group_values"][0]
        samples = tuple(s for s in samples if s.slot["risk_rule_id"] == rule)
        _verify(0 < len(samples) < len(all_slots))
        _verify(scope == group("study", [s.slot["slot_id"] for s in samples],
                               ["risk_rule_id"], [rule], [parent["group_id"]]))
    if name == WV:
        return appearance_basis(scope["group_id"], samples, view.plan["analysis_policy"])
    _verify(name == QC)
    return demand_basis(scope["group_id"], view, samples)
