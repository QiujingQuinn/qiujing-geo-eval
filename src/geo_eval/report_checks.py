"""Validate the report against the original frozen view, including hidden sums."""

from functools import lru_cache

from .exchange import require
from .metrics.groups import sequence


def flat_check(schema):
    """Factor the pinned flat, closed Detail schema by field, caching scalar checks."""
    spec = schema.schema["$defs"]["ReportDetail"]
    props = spec["properties"]
    require(set(spec) == {"type", "properties", "required", "additionalProperties"}
            and not spec["additionalProperties"] and set(spec["required"]) == props.keys())
    checks = {k: schema.evolve(schema=v) for k, v in props.items()}

    @lru_cache(maxsize=16384, typed=True)
    def valid(key, value):
        return checks[key].is_valid(list(value) if type(value) is tuple else value)

    def check(obj):
        require(type(obj) is dict and obj.keys() == props.keys())
        for k, v in obj.items():
            if k in ("unit_ids", "reason_codes"):
                require(type(v) is list and all(type(x) is str for x in v))
                v = tuple(v)
            else:
                require(not isinstance(v, (dict, list, tuple)))
            require(valid(k, v))
    return check


def verify_graph(view, records, gates, scopes):
    # Re-derive every partition including source-only risk links. Forward
    # construction only references earlier nodes, so equality also proves acyclicity.
    by_id = {r.gid: r for r in records}
    require(len(records) == len(by_id) and by_id.keys() == scopes.keys(), "invalid_scope")
    decisions = []
    for fresh, decision in sequence(view, scopes, by_id):
        row = by_id[fresh.gid]
        require(fresh.scope == row.scope, "invalid_scope")
        require(fresh.metrics == row.metrics and fresh.details == row.details
                and fresh.issues == row.issues, "invalid_state")
        if decision:
            decisions.append(decision)
    require(decisions == gates, "invalid_scope")
