"""Per-scope measures over current human decisions."""

from decimal import Decimal
from fractions import Fraction

from ..validation.formats import utc
from .core import Tally, binary
from .view import VALID, TECHNICAL, index
from .weighted import appearance_basis, demand_basis


def operations(out, samples):
    for state in (*VALID, *TECHNICAL, "not_run"):
        tally = Tally(out, "ops.status_count." + state)
        for s in samples:
            label = s.run["run_status"]
            tally.add("slot", s.slot["slot_id"], label, int(label == state), count=True)
        tally.emit("count")
    events = Tally(out, "ops.attempt_event_count")
    for s in samples:
        for event in s.attempts:
            events.add("attempt", event["attempt_id"], event["status"], 1, count=True)
    events.emit("count")
    for name, positive, attempted in (
        ("attempt_coverage", VALID + TECHNICAL, False),
        ("valid_coverage", VALID, False),
        ("valid_per_attempted", VALID, True),
        ("technical_failure_rate", TECHNICAL, True),
    ):
        t = Tally(out, "ops." + name)
        for s in samples:
            label = s.run["run_status"]
            if attempted and label == "not_run":
                t.omit("run", s.rid, label)
            else:
                t.add("run", s.rid, label, int(label in positive))
        t.emit()


def visibility(out, valid, policy, *, samples=None):
    weights = {k: Fraction(Decimal(v)) for k, v in policy["appearance_weights"].items()}
    mention = Tally(out, "visibility.mention_rate")
    basis = appearance_basis(out.gid, valid if samples is None else samples, policy)
    weighted = Tally(out, "visibility.weighted_visibility", basis=basis)
    rec = Tally(out, "visibility.explicit_recommendation_rate")
    for s in valid:
        a = s.annotation
        mention.add("run", s.rid, a["mention"], binary(a["mention"]))
        label = a["appearance"]
        weighted.add("run", s.rid, label, weights.get(label), ceiling=weights["substantive"])
        eligible = s.query["recommendation_eligible"]
        label = a["recommendation"]
        if eligible == "yes":
            rec.add("run", s.rid, label, binary(label, "explicit"))
        else:
            rec.omit("run", s.rid, "eligible_" + eligible, eligible == "unknown", label)
    for tally in (mention, weighted, rec):
        tally.emit()


UNDECIDED = ("unsupported", "ambiguous")


def severe(fact):
    if fact["factual_label"] == "correct" or fact["severity"] in ("low", "medium"):
        return 0
    if fact["factual_label"] in UNDECIDED or fact["severity"] == "unknown":
        return None
    return 1


def accuracy(out, valid):
    tallies = [Tally(out, "accuracy." + name) for name in (
        "factual_accuracy", "unknown_rate", "decision_coverage",
        "confirmed_correct_rate", "severe_error_count")]
    fa, ur, dc, cr, errors = tallies
    for s in valid:
        if s.annotation["claim_inventory_complete"] != "yes":
            for t in tallies:
                t.omit("run", s.rid, "inventory_incomplete", True)
        for f in s.facts:
            key = "claim_instance", f["claim_instance_id"]
            label = f["factual_label"]
            unknown = label in UNDECIDED
            correct = int(label == "correct")
            if unknown:
                fa.omit(*key, "undecided", label=label)
            else:
                fa.add(*key, label, correct)
            ur.add(*key, label, int(unknown))
            dc.add(*key, label, int(not unknown))
            cr.add(*key, label, correct)
            errors.add(*key, label + "." + f["severity"], severe(f), count=True)
            if f["severity"] == "unknown" or severe(f) is None:
                out.issue(errors.name, *key, "severity_or_error_unknown")
            elif severe(f):
                out.issue(errors.name, *key, "severe_error", "error")
    for t in tallies:
        t.emit("count" if t is errors else "exact")


def coverage(out, view, valid, samples):
    recall = Tally(out, "coverage.claim_recall")
    for s in valid:
        if s.slot["expected_facts_state"] == "unknown":
            recall.omit("run", s.rid, "expected_set_unknown", True)
        for row in s.coverage:
            gold = view.gold[row["gold_snapshot_id"]]
            key = "expected_coverage", row["coverage_id"]
            if gold["validity_state"] != "yes":
                recall.omit(*key, "gold_unknown", True)
                continue
            at = utc(s.run["timestamp"])
            if (at < utc(gold["valid_from"]) or
                    (gold["valid_to"] and at >= utc(gold["valid_to"])) or
                    (gold["channel_scope"] and gold["channel_scope"] != s.query["constraints"])):
                recall.omit(*key, "gold_out_of_scope")
                continue
            label = row["match_state"]
            recall.add(*key, label, binary(label, "correct"))
    recall.emit("confirmed")
    qc = Tally(out, "coverage.query_coverage", basis=demand_basis(out.gid, view, samples))
    if view.plan["demand_population_state"] == "unknown":
        qc.omit("group", out.gid, "demand_population_unknown", True)
    decisions = index(view.data["demand_assessments"], "core_query_id")
    cores = {s.query["core_query_id"] for s in samples}
    full = len(samples) == len(view.samples)
    members = set_of_slots(samples)
    outside = {s.query["core_query_id"] for s in view.samples
               if s.slot["slot_id"] not in members}
    for rule in view.plan["demand_rules"]:
        core = rule["core_query_id"]
        if not full and core not in cores:
            continue
        if core in outside:
            qc.omit("core_query", core, "shared_demand_scope", True)
            continue
        label = decisions[core]["achieved"]
        qc.add("core_query", core, label, binary(label), weight=Decimal(rule["weight"]))
    qc.emit()


def set_of_slots(samples):
    return {s.slot["slot_id"] for s in samples}


def overdue(out, view):
    t = Tally(out, "freshness.overdue_review_rate")
    if view.data["governance_population_state"] == "unknown":
        t.omit("group", out.gid, "governance_population_unknown", True)
    for r in view.data["governance_reviews"]:
        key = "governance_review", r["review_snapshot_id"]
        scope = r["active"], r["monitored"]
        deadline = r["next_review_at"]
        if "no" in scope:
            t.omit(*key, "outside_monitoring")
        elif not deadline:
            why = r["uncertainty_reasons"]["next_review_at"]["kind"]
            t.omit(*key, "missing_deadline", why != "not_applicable")
        elif "unknown" in scope:
            t.omit(*key, "monitoring_unknown", True)
        elif utc(r["as_of"]) <= utc(deadline):
            t.add(*key, "not_past_deadline", 0)
        else:
            state = r["review_state"]
            t.add(*key, state, binary(state, "incomplete"))
    t.emit()


def outdated(out, valid):
    t = Tally(out, "freshness.outdated_answer_rate")
    for s in valid:
        labels = {f["freshness_label"] for f in s.facts}
        for f in s.facts:
            out.detail(t.name, "claim_instance", f["claim_instance_id"], f["freshness_label"])
        if s.annotation["claim_inventory_complete"] != "yes":
            t.omit("run", s.rid, "inventory_incomplete", True)
        elif not labels.intersection(("current", "outdated", "historical")):
            t.omit("run", s.rid, "only_unknown" if "unknown" in labels else "no_temporal_fact")
        else:
            label = "outdated" if "outdated" in labels else (
                "unknown" if "unknown" in labels else "no_outdated")
            t.add("run", s.rid, label, binary(label, "outdated"))
    t.emit()
