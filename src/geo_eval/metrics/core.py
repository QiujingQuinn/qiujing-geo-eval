"""Exact additive contributions and in-memory contract records."""

from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
from hashlib import sha256
import json

from ..contract import canonical_number

SCALE = 10**12


def rounded(x):
    """Round a rational once. Fraction.__round__ ties to even."""
    if x is None:
        return None
    return Decimal(f"{round(Fraction(x) * SCALE)}e-12")


def exact(x, reasons):
    """Encode a terminating sum only when D30 can represent it losslessly."""
    if x is None:
        return None
    # Integers up to 64 digits need neither Decimal division nor expansion.
    if type(x) is int and -10**64 < x < 10**64:
        return x
    q = x if type(x) is Fraction else Fraction(x)
    if q.denominator == 1 and -10**64 < q.numerator < 10**64:
        return q.numerator
    # Bound the decimal conversion even for long legal Plan strings. These
    # comparisons concern representation only. The accumulator keeps q.
    if q and (abs(q) < Fraction(1, 10**64) or abs(q) >= 10**128):
        if "outside_d30" not in reasons:
            reasons.append("outside_d30")
        return None
    with localcontext(Context(prec=130, rounding=ROUND_HALF_EVEN)):
        value = Decimal(q.numerator) / Decimal(q.denominator)
    try:
        canonical_number(value)
        if value == q:
            return int(value) if q.denominator == 1 else value
    except ValueError:
        pass
    if "outside_d30" not in reasons:
        reasons.append("outside_d30")
    return None


def group(kind, slots, keys=(), values=(), parents=()):
    parts = [kind, list(keys), list(values), sorted(slots), sorted(parents)]
    raw = json.dumps(parts, separators=(",", ":"), ensure_ascii=True).encode()
    return dict(group_id="GR." + sha256(raw).hexdigest(), group_type=kind,
                group_keys=parts[1], group_values=parts[2], slot_ids=parts[3],
                member_group_ids=parts[4])


def result(gid, name, status, value=None, *, n=None, d=None, unit="ratio",
           eligible=None, unknown=None, uncertain=0, bounds=(None, None),
           conditional=None, reasons=()):
    codes = sorted(set(reasons))
    numerator, denominator = exact(n, codes), exact(d, codes)
    return dict(group_id=gid, metric_id=name, status=status, unit=unit,
                value=value, numerator=numerator, denominator=denominator,
                eligible_count=eligible, unknown_count=unknown,
                known_count=None if eligible is None else eligible - unknown,
                unknown_applicability_count=uncertain, lower_bound=rounded(bounds[0]),
                upper_bound=rounded(bounds[1]), conditional_value=rounded(conditional),
                interval=None, reason_codes=codes, details_ref="details.csv")


class Records:
    """A single group. Non-additive observations never enter the tallies."""

    def __init__(self, scope):
        self.scope = scope
        self.gid = scope["group_id"]
        self.metrics = {}
        self.details = []
        self.issues = []
        self._weighted = {}

    def detail(self, metric, kind, identity, label, role="diagnostic", *,
               n=None, d=None, weight=None, value=None, reason=None):
        codes = [reason] if reason else []
        ids = [identity] if isinstance(identity, str) else list(identity)
        self.details.append(dict(group_id=self.gid, metric_id=metric, unit_type=kind,
                                 unit_ids=ids, label=label, role=role, numerator=exact(n, codes),
                                 denominator=exact(d, codes), weight=exact(weight, codes),
                                 value=value, reason_codes=codes))

    def issue(self, metric, kind, identity, code, severity="warning"):
        self.issues.append(dict(group_id=self.gid, metric_id=metric, code=code,
                                severity=severity, object_type=kind, object_id=identity,
                                message=code.replace("_", " ")))

    def finish(self, name, status, value=None, **fields):
        if name in self.metrics:
            raise ValueError("duplicate metric")
        row = result(self.gid, name, status, value, **fields)
        self.metrics[name] = row
        self.detail(name, "summary", self.gid, status, "aggregate", value=value)
        for reason in row["reason_codes"]:
            self.issue(name, "group", self.gid, reason)
        return row


class Tally:
    """Unknown labels stay in a fixed denominator. Uncertain membership blocks it."""

    def __init__(self, records, name, *, basis=None):
        self.basis = basis
        if basis is not None:
            records._weighted[name] = basis
        self.out, self.name = records, name
        self.n = self.d = self.unresolved = self.maximum = Fraction()
        self.size = self.unknown = self.uncertain = 0
        self.reasons = set()
        self.exclusions = {}

    def omit(self, kind, identity, reason, uncertain=False, label=None):
        self.uncertain += int(uncertain)
        self.exclusions[reason] = self.exclusions.get(reason, 0) + 1
        self.reasons.add(reason)
        self.out.detail(self.name, kind, identity, label or reason,
                        "unknown_applicability" if uncertain else "excluded", reason=reason)

    def add(self, kind, identity, label, score, *, weight=None, ceiling=1, count=False):
        w = 1 if weight is None else Fraction(weight)
        self.size += 1
        self.d += w
        part = None if score is None else w * score
        if self.basis is not None:
            self.basis.check_part(self.size-1, kind, identity, label, part, w, weight, ceiling)
        if part is None:
            self.unknown += 1
            self.unresolved += w
            self.maximum += w * ceiling
            self.reasons.add("unknown_label")
        else:
            self.n += part
        self.out.detail(self.name, kind, identity, label, "included", n=part,
                        d=None if count else w, weight=weight,
                        reason="unknown_label" if part is None else None)

    def emit(self, mode="exact"):
        if self.basis is not None:
            self.basis.check_tally(self)
        count = mode == "count"
        confirmed = mode == "confirmed"
        n, d = self.n, self.d
        bounds = None, None
        known = d - self.unresolved
        conditional = None
        value = None
        if self.uncertain:
            status = "unknown"
            self.reasons.add("uncertain_population")
            if not count and d and (confirmed or known):
                conditional = n / (d if confirmed else known)
            n = d = None
        elif not d and not count:
            status = "not_applicable"
            self.reasons.add("empty_denominator")
        elif self.unknown and not confirmed:
            status = "unknown"
            if not count:
                bounds = n / d, (n + self.maximum) / d
                conditional = n / known if known else None
            n = None
        else:
            status = "confirmed_only" if confirmed else "measured"
            value = int(n) if count else rounded(n / d)
        for reason, size in sorted(self.exclusions.items()):
            self.out.detail(self.name, "summary", reason, "omitted_count", value=size)
        if self.unknown and not count:
            self.out.detail(self.name, "group", self.out.gid, "known_coverage",
                            value=rounded(Fraction(self.size - self.unknown, self.size)))
        return self.out.finish(self.name, status, value, n=n, d=None if count else d,
                               unit="count" if count else "ratio", eligible=self.size,
                               unknown=self.unknown, uncertain=self.uncertain, bounds=bounds,
                               conditional=conditional, reasons=self.reasons)


def binary(label, positive="yes"):
    return None if label == "unknown" else int(label == positive)
