"""Study measures, separate governance and the minimum risk subgroups."""

from collections import defaultdict

from ..citation import audit
from .core import Records, group
from .dimensions import accuracy, coverage, operations, outdated, overdue, visibility
from .risk import gate
from .view import index


def measures(view, samples, scope):
    out = Records(scope)
    valid = [s for s in samples if s.valid]
    operations(out, samples)
    visibility(out, valid, view.plan["analysis_policy"], samples=samples)
    accuracy(out, valid)
    audit(out, view, valid)
    coverage(out, view, valid, samples)
    outdated(out, valid)
    for s in samples:
        if not s.valid:
            for name in out.metrics:
                if not name.startswith("ops.") and name != "coverage.query_coverage":
                    out.detail(name, "run", s.rid, s.run["run_status"], "excluded",
                               reason="invalid_run")
    return out


def risk_scopes(view, samples, parent):
    rules = index(view.plan["risk_rules"], "risk_rule_id")
    subsets = defaultdict(list)
    for s in samples:
        subsets[s.slot["risk_rule_id"]].append(s)
    if len(subsets) <= 1:
        yield parent, gate(parent, samples, view.gold, rules.get(next(iter(subsets), None)))
        return
    base = parent.scope
    for rid, members in subsets.items():
        scope = group(base["group_type"], [s.slot["slot_id"] for s in members],
                      [*base["group_keys"], "risk_rule_id"],
                      [*base["group_values"], rid or "(unconfigured)"], [parent.gid])
        rule = rules.get(rid)
        child = measures(view, members, scope)
        decision = gate(child, members, view.gold, rule)
        needed = set(decision["metric_ids"])
        child.metrics = {k: v for k, v in child.metrics.items() if k in needed}
        child._weighted = {k: v for k, v in child._weighted.items() if k in needed}
        child.details = [d for d in child.details if d["metric_id"] in needed]
        child.issues = [i for i in child.issues if i["metric_id"] in needed]
        yield child, decision


def study(view):
    scope = group("study", [s.slot["slot_id"] for s in view.samples])
    main = measures(view, view.samples, scope)
    governance = Records(group("governance", [], ["study_id"], [view.plan["study_id"]]))
    overdue(governance, view)
    records, gates = [main, governance], []
    for child, decision in risk_scopes(view, view.samples, main):
        if child is not main:
            records.append(child)
        gates.append(decision)
    return records, gates
