"""Statistics on pre-registered samples. All means consume exact fractions."""

from collections import Counter
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from itertools import combinations
from math import comb

from .core import rounded
from .stability import dispersion, pair_detail, temporal_sd

MR = "visibility.mention_rate"
J = "stability.fact_jaccard"
SD = "stability.temporal_sd"
Z = Decimal("1.959963984540054")
DESIGN = "dependence_or_design_unknown"
BINARY = {MR, "visibility.explicit_recommendation_rate", "citation.presence_rate",
          "citation.target_source_rate", "ops.attempt_coverage", "ops.valid_coverage"}


def wilson(k, n):
    if not (type(n) is int and type(k) is int and 0 <= k <= n and n):
        return None
    with localcontext(Context(prec=100)):
        p = Decimal(k) / n
        scale = 1 + Z**2 / n
        center = p + Z**2 / (2*n)
        width = Z * ((p*(1-p) + Z**2 / (4*n)) / n).sqrt()
        return dict(method="wilson", confidence=Decimal("0.95"),
                    lower=rounded((center-width)/scale), upper=rounded((center+width)/scale))


def intervals(out, policy, samples, conditions, comparable):
    cores = {s.query["core_query_id"] for s in samples}
    reason = policy["independence_reason"].strip().casefold()
    justified = (policy["independence"] == "justified_bernoulli"
                 and any(c.isalpha() for c in reason)
                 and reason not in {"unknown", "n/a", "none", "no", "未知", "无", "yes",
                                    "independent", "justified_bernoulli", "tbd", "todo", "独立"}
                 and not any(x in reason for x in ("not independent", "not justified", "不独立", "无依据"))
                 and comparable and len(cores) == len(samples)
                 and out.scope["group_type"] in {"study", "repeat", "core_query"}
                 and all(conditions[s.slot["condition_id"]]["session_state"] == "new"
                         and conditions[s.slot["condition_id"]]["memory_state"] in
                         ("off", "not_applicable") for s in samples))
    for name, row in out.metrics.items():
        if (justified and name in BINARY and row["status"] == "measured"
                and not row["unknown_count"] and not row["unknown_applicability_count"]
                and row["conditional_value"] is None and row["denominator"] == len(samples)):
            row["interval"] = wilson(row["numerator"], row["denominator"])
        if row["interval"] is None:
            row["reason_codes"].append(DESIGN)


def repeated(out, samples, *, comparable=True):
    result = dispersion(out, samples)
    if not comparable and result["eligible_count"] >= 2:
        result.update(status="unknown", value=None, reason_codes=["incomparable"])
        out.details[-1].update(label="unknown", value=None)
        out.issue(result["metric_id"], "group", out.gid, "incomparable")
    valid = sorted((s for s in samples if s.valid), key=lambda s: s.rid)
    actual = comb(len(valid), 2)
    counts = Counter(planned_pairs=comb(len(samples), 2), actual_pairs=actual,
                     measured_pairs=0, empty_union=0, inventory_incomplete=0,
                     incomparable=0, unscheduled=0)
    total = Fraction()
    for s in samples:
        if not s.valid:
            out.detail(J, "run", s.rid, s.run["run_status"], "excluded", reason="invalid_run")
    if len(valid) > 100:
        counts["unscheduled"] = actual
    else:
        for a, b in combinations(valid, 2):
            reason, n, d, _ = pair_detail(out, a, b, comparable=comparable)
            if reason:
                counts[reason] += 1
            else:
                counts["measured_pairs"] += 1
                total += Fraction(n, d)
    for name, amount in counts.items():
        out.detail(J, "summary", name, name, value=amount)
    known = counts["measured_pairs"]
    missing = actual - known - counts["empty_union"]
    mean = total / known if known else None
    reasons = [x for x in ("empty_union", "inventory_incomplete", "incomparable") if counts[x]]
    if counts["unscheduled"]:
        status = "incomplete"
        reasons.append("resource_limit")
    elif not actual:
        status = "not_applicable"
        reasons.append("too_few_runs")
    else:
        status = "unknown" if missing else "measured" if known else "not_applicable"
    return out.finish(J, status, None if missing else rounded(mean), eligible=known+missing,
                      unknown=missing, conditional=mean if missing else None, reasons=reasons)


def windows(out, by_window):
    series = []
    for wid, signature, samples in by_window:
        labels = Counter(s.annotation["mention"] for s in samples if s.valid)
        n = sum(labels.values())
        rate = Fraction(labels["yes"], n) if n and not labels["unknown"] else None
        series.append((wid, signature, rate))
        for key, count in (("planned", len(samples)), ("valid", n), ("unknown", labels["unknown"])):
            out.detail(SD, "summary", [wid, key], key, value=count)
        for reason, flag in (("missing_window", not n), ("unknown_label", labels["unknown"]),
                             ("incomparable", signature is None)):
            if flag:
                out.issue(SD, "window", wid, reason)
    return temporal_sd(out, series)
