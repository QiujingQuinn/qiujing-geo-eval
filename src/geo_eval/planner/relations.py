"""Static relations only. Never infer observations or semantic judgments."""

from decimal import Decimal

from ..validation.diagnostics import Failure
from ..validation.formats import utc, _host
from ..validation.paths import relative, fold

IDENTITY = {
    "entities": ("entity_id", "entity_version"),
    "queries": ("query_id", "query_version"),
    "conditions": ("condition_id",),
    "slots": ("slot_id",),
    "gold_snapshots": ("gold_snapshot_id",),
    "target_source_sets": ("set_id",),
    "demand_rules": ("core_query_id",),
    "risk_rules": ("risk_rule_id",),
    "thresholds": ("metric_id", "operator"),
}
COMBINATION = ("query_id", "query_version", "condition_id", "replicate_id")
SETS = {"aliases", "gold_snapshot_ids", "exact_hosts", "exact_urls",
        "critical_claim_ids", "applicable_metrics"}
STATES = {"query_class", "recommendation_eligible", "session_state", "memory_state",
          "authorization_state", "validity_state", "expected_facts_state",
          "demand_population_state", "analysis_policy.independence"}


def key(record, fields):
    return tuple(record[f] for f in fields)


def index(rows, fields):
    result = {}
    for row in rows:
        identity = key(row, fields)
        if identity in result:
            raise Failure("duplicate_key", field=".".join(fields))
        result[identity] = row
    return result


def reasons(row):
    required = {}
    for field, value in row.items():
        if value is None or (field in STATES and value in ("unknown", "not_applicable")):
            required[field] = value
    if "analysis_policy" in row:
        for name, value in row["analysis_policy"].items():
            if value is None or (name == "independence" and value == "unknown"):
                required["analysis_policy." + name] = value
    why = row["uncertainty_reasons"]
    if required.keys() != why.keys():
        raise Failure("invalid_scope", field="uncertainty_reasons")
    for field, value in required.items():
        kind = why[field]["kind"]
        if (not why[field]["reason"].strip()
                or (value == "not_applicable" and kind != value)
                or (value == "unknown" and kind == "not_applicable")):
            raise Failure("invalid_scope", field=field)


def window(record):
    start, end = utc(record["window_start"]), utc(record["window_end"])
    if start >= end:
        raise Failure("invalid_state", field="window_end")
    return start, end


def validity(gold):
    start = gold["valid_from"] and utc(gold["valid_from"])
    end = gold["valid_to"] and utc(gold["valid_to"])
    if start and end and end <= start:
        raise Failure("invalid_gold", field="valid_to")
    if gold["validity_state"] == "yes":
        if not start:
            raise Failure("invalid_gold", field="valid_from")
        for field in ("market", "channel_scope", "valid_to"):
            if gold[field] is None and gold["uncertainty_reasons"][field]["kind"] != "not_applicable":
                raise Failure("invalid_gold", field=field)
    return start, end


def check(plan):
    reasons(plan)
    tables = {}
    for name, fields in IDENTITY.items():
        if name != "thresholds":
            tables[name] = index(plan[name], fields)
            for row in plan[name]:
                reasons(row)
    index(plan["slots"], COMBINATION)

    def lookup(name, *identity):
        if identity not in tables[name]:
            raise Failure("dangling_ref", field=name)
        return tables[name][identity]

    weights = plan["analysis_policy"]["appearance_weights"]
    if not 0 <= Decimal(weights["passing"]) <= Decimal(weights["substantive"]) <= 1:
        raise Failure("invalid_scope", field="analysis_policy.appearance_weights")
    synthetic = plan["evidence_kind"] == "synthetic"
    if not synthetic and plan["disclosure_scope"] == "synthetic":
        raise Failure("invalid_scope", field="disclosure_scope")
    start, end = window(plan)
    windows = {}
    for row in plan["conditions"]:
        a, b = window(row)
        if a < start or b > end:
            raise Failure("invalid_state", field="conditions.window_start")
        if (row["interface"] == "synthetic") != synthetic:
            raise Failure("invalid_scope", field="conditions.interface")
        windows[row["condition_id"]] = a, b

    cores = set()
    for query in plan["queries"]:
        lookup("entities", query["target_entity_id"], query["target_entity_version"])
        cores.add(query["core_query_id"])
    for rule in plan["demand_rules"]:
        if rule["core_query_id"] not in cores:
            raise Failure("dangling_ref", field="core_query_id")
        if Decimal(rule["weight"]) <= 0:
            raise Failure("invalid_scope", field="weight")
    population = plan["demand_population_state"]
    if population != "unknown" and (population == "yes") != bool(plan["demand_rules"]):
        raise Failure("invalid_scope", field="demand_population_state")

    for sources in plan["target_source_sets"]:
        for host in sources["exact_hosts"]:
            try:
                valid = host.isascii() and host == host.lower() and _host(host)
            except ValueError:
                valid = False
            if not valid:
                raise Failure("invalid_scope", field="exact_hosts")
    periods, refs, claims = {}, {}, set()
    for gold in plan["gold_snapshots"]:
        lookup("entities", gold["entity_id"], gold["entity_version"])
        claims.add(gold["claim_id"])
        path = gold["provenance_ref"]
        relative(path)
        if refs.setdefault(fold(path), path) != path:
            raise Failure("unsafe_path", field="provenance_ref")
        periods[gold["gold_snapshot_id"]] = validity(gold)

    for risk in plan["risk_rules"]:
        if not claims.issuperset(risk["critical_claim_ids"]):
            raise Failure("dangling_ref", field="critical_claim_ids")
        index(risk["thresholds"], IDENTITY["thresholds"])
        metrics = set(risk["applicable_metrics"])
        for threshold in risk["thresholds"]:
            reasons(threshold)
            if threshold["metric_id"] not in metrics:
                raise Failure("invalid_scope", field="thresholds.metric_id")

    for pos, slot in enumerate(plan["slots"]):
        query = lookup("queries", slot["query_id"], slot["query_version"])
        lookup("conditions", slot["condition_id"])
        a, b = windows[slot["condition_id"]]
        for name, field in (("target_source_sets", "target_source_set_id"),
                            ("risk_rules", "risk_rule_id")):
            if slot[field] is not None:
                lookup(name, slot[field])
        ids, state = slot["gold_snapshot_ids"], slot["expected_facts_state"]
        if state != "unknown" and (state == "yes") != bool(ids):
            raise Failure("invalid_scope", field="expected_facts_state", location=f"slots[{pos}]")
        for gid in ids:
            gold = lookup("gold_snapshots", gid)
            first, last = periods[gid]
            # Only rule out statically impossible matches. Actual observation
            # time, channel and evidence still require separate verification.
            if (gold["entity_id"] != query["target_entity_id"]
                    or gold["entity_version"] != query["target_entity_version"]
                    or (gold["market"] and gold["market"] != query["market"])
                    or (state == "yes" and gold["validity_state"] != "yes")
                    or (first and first >= b) or (last and last <= a)):
                raise Failure("invalid_gold", field="gold_snapshot_ids", location=f"slots[{pos}]")
