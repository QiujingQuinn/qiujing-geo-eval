"""Fixed vectors only. Callers select a registered pair or window series."""

from decimal import Context, Decimal, localcontext
from fractions import Fraction

from .core import SCALE, rounded


def _root(x):
    # Check the midpoint with exact squares, including rational half ties.
    for precision in (60, 110):
        with localcontext(Context(prec=precision)):
            root = (Decimal(x.numerator) / Decimal(x.denominator)).sqrt()
            i = int(root * SCALE)
        if i*i <= x*SCALE**2 < (i+1)**2:
            break
    else:
        from math import isqrt
        i = isqrt(x.numerator * SCALE**2 // x.denominator)
    delta = 4*x*SCALE**2 - (2*i+1)**2
    return Decimal(f"{i + int(delta > 0 or (delta == 0 and i % 2))}e-12")


def _scope(sample):
    slot = sample.slot
    return (sample.query["core_query_id"], slot["query_id"], slot["query_version"],
            slot["condition_id"], tuple(sorted(slot["gold_snapshot_ids"])),
            slot["target_source_set_id"], slot["risk_rule_id"])


def dispersion(out, samples):
    name = "stability.repeated_mention_dispersion"
    labels = []
    for s in samples:
        if s.valid:
            labels.append(s.annotation["mention"])
            out.detail(name, "run", s.rid, labels[-1], "included")
        else:
            out.detail(name, "run", s.rid, s.run["run_status"], "excluded", reason="invalid_run")
    n = len(labels)
    fields = dict(unit="dispersion", eligible=n, unknown=labels.count("unknown"))
    if len({_scope(s) for s in samples}) > 1:
        return out.finish(name, "unknown", reasons=["incomparable"], **fields)
    if n < 2:
        return out.finish(name, "not_applicable", reasons=["too_few_runs"], **fields)
    if "unknown" in labels:
        return out.finish(name, "unknown", reasons=["unknown_label"], **fields)
    p = Fraction(labels.count("yes"), n)
    return out.finish(name, "measured", _root(p*(1-p)), **fields)


def pair_detail(out, left, right, *, comparable=True):
    """Emit one observation. Single-pair and group summaries are separate."""
    name = "stability.fact_jaccard"
    pair = sorted([left.rid, right.rid])
    if left.rid == right.rid or not (left.valid and right.valid):
        raise ValueError("two distinct valid answers required")
    if _scope(left) != _scope(right):
        reason = "incomparable"
    elif any(s.annotation["claim_inventory_complete"] != "yes" for s in (left, right)):
        reason = "inventory_incomplete"
    elif not comparable:
        reason = "incomparable"
    else:
        reason = None
    if reason:
        out.detail(name, "pair", pair, reason, "excluded", reason=reason)
        return reason, None, None, None
    a, b = ({f["semantic_key"] for f in s.facts} for s in (left, right))
    n, d = len(a & b), len(a | b)
    if not d:
        out.detail(name, "pair", pair, "empty_set", "excluded", reason="empty_union")
        return "empty_union", 0, 0, None
    value = rounded(Fraction(n, d))
    out.detail(name, "pair", pair, "both_present" if a and b else "empty_set",
               "included", n=n, d=d, value=value)
    return None, n, d, value


def jaccard(out, left, right):
    name = "stability.fact_jaccard"
    reason, n, d, value = pair_detail(out, left, right)
    if reason == "empty_union":
        return out.finish(name, "not_applicable", n=0, d=0, eligible=0, unknown=0,
                          reasons=[reason])
    if reason:
        return out.finish(name, "unknown", reasons=[reason])
    return out.finish(name, "measured", value, n=n, d=d, eligible=1, unknown=0)


def temporal_sd(out, windows):
    """Each planned window supplies (ID, verified comparable signature, exact rate).

    Use None for missing observations or unverifiable signatures. No scheduling.
    """
    name = "stability.temporal_sd"
    values, scopes, ids = [], set(), set()
    for wid, signature, rate in windows:
        if wid in ids:
            raise ValueError("duplicate window")
        ids.add(wid)
        scopes.add(signature)
        if rate is not None:
            if type(rate) not in (Decimal, Fraction, int) or not 0 <= rate <= 1:
                raise ValueError("expected an exact rate")
            values.append(Fraction(rate))
        out.detail(name, "window", wid, "unknown" if rate is None else "rate",
                   "included", value=rounded(rate))
    n = len(ids)
    fields = dict(unit="dispersion", eligible=n, unknown=n-len(values))
    if n < 2:
        return out.finish(name, "not_applicable", reasons=["too_few_windows"], **fields)
    if len(scopes) != 1 or None in scopes or len(values) != n:
        return out.finish(name, "unknown", reasons=["incomparable_or_missing"], **fields)
    mean = sum(values)/n
    out.detail(name, "group", out.gid, "mean", value=rounded(mean))
    variance = sum((x-mean)**2 for x in values)/(n-1)
    return out.finish(name, "measured", _root(variance), **fields)
