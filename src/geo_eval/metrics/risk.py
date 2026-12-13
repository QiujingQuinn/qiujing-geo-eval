"""Thresholds consume machine values from this rule's own sample only."""

from decimal import Decimal

from .dimensions import UNDECIDED, severe


def gate(out, samples, gold, rule):
    failed, pending, claims = set(), set(), set()
    metrics = set(rule["applicable_metrics"]) if rule else set()
    critical = set(rule["critical_claim_ids"]) if rule else set()
    configured = bool(metrics or critical)
    if configured:
        for s in samples:
            if not s.valid:
                continue
            if s.annotation["claim_inventory_complete"] != "yes":
                pending.add("inventory_incomplete")
            if s.run["citation_observable"] != "no" and s.annotation["citation_audit_complete"] != "yes":
                pending.add("audit_incomplete")
            if critical:
                for row in s.coverage:
                    snapshot = gold[row["gold_snapshot_id"]]
                    if snapshot["claim_id"] in critical and row["match_state"] == "unknown":
                        pending.add("critical_coverage_unknown")
            for f in s.facts:
                if not critical:
                    continue
                snapshot = gold.get(f["gold_snapshot_id"])
                if snapshot and snapshot["claim_id"] not in critical:
                    continue
                if f["factual_label"] in UNDECIDED or severe(f) is None or (not snapshot and severe(f)):
                    pending.add("critical_unknown")
                elif severe(f):
                    failed.add("critical_severe_error")
                else:
                    continue
                claims.add(f["claim_instance_id"])
        accepted = set()
        for threshold in rule["thresholds"]:
            name = threshold["metric_id"]
            row = out.metrics.get(name)
            if not row or row["value"] is None:
                continue
            if row["status"] == "confirmed_only":
                if threshold["accepted_measure"] != "confirmed_proportion":
                    pending.add("exact_required")
                    continue
                accepted.add(name)
            x, limit = row["value"], Decimal(threshold["limit"])
            if (x < limit if threshold["operator"] == "gte" else x > limit):
                failed.add("threshold_violation")
                out.issue(name, "risk_rule", rule["risk_rule_id"], "threshold_violation", "error")
        for name in metrics:
            row = out.metrics.get(name)
            if not row or row["value"] is None:
                pending.add("required_metric_unavailable")
            elif row["status"] == "confirmed_only" and name not in accepted:
                pending.add("exact_required")
    status = ("not_configured" if not configured else "fail" if failed else
              "pending" if pending else "pass")
    return dict(group_id=out.gid, risk_rule_id=rule["risk_rule_id"] if rule else None,
                status=status, reason_codes=sorted(failed | pending) if configured else ["no_rule"],
                metric_ids=sorted(metrics), claim_instance_ids=sorted(claims))
