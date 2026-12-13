"""Relations for a complete human view. No inference from answer text or URLs."""

from .drafts import VALID
from .exchange import require
from .planner import encode
from .planner.relations import index, key, validity
from .validation.diagnostics import Failure
from .validation.formats import utc

# Table, logical key and immutable scope. Labels and reasons may be reviewed.
TYPES = {
    "run_annotation": ("run_annotations", "annotation_id", ("run_id",)),
    "claim_instance": ("claim_instances", "claim_instance_id",
                       ("run_id", "entity_id", "entity_version", "predicate", "value",
                        "unit", "qualifiers", "semantic_key", "gold_snapshot_id")),
    "expected_coverage": ("expected_coverage", "coverage_id", ("run_id", "gold_snapshot_id")),
    "claim_evidence_link": ("claim_evidence_links", "link_id",
                            ("run_id", "claim_instance_id", "citation_id")),
    "joint_support": ("joint_support", "joint_id", ("run_id", "claim_instance_id")),
    "demand_assessment": ("demand_assessments", "core_query_id", ()),
    "governance_review": ("governance_reviews", "review_snapshot_id",
                          ("gold_snapshot_id", "as_of")),
}
SOURCE = ("evidence_id", "evidence_version")
ENTITY = ("entity_id", "entity_version")
STATES = set("""mention appearance recommendation claim_inventory_complete citation_audit_complete
    access_scope available display_status requires_evidence freshness_label severity match_state
    relation_label state achieved monitored active review_state governance_population_state""".split())


def explain(row):
    reasons = row["uncertainty_reasons"]
    needed = {k for k, v in row.items() if v is None or
              (k in STATES and v in ("unknown", "not_applicable", "uncertain"))}
    for k in ("claim_inventory_complete", "citation_audit_complete", "available"):
        if row.get(k) == "no":
            needed.add(k)
    require(needed == reasons.keys(), "invalid_scope")
    for field, item in reasons.items():
        require(item["reason"].strip(), "invalid_scope")
        if row[field] is not None:
            require((row[field] == "not_applicable") == (item["kind"] == "not_applicable"),
                    "invalid_scope")
    require(all(v.strip() for v in row.values() if isinstance(v, str)), "invalid_scope")


def lookup(table, identity):
    require(identity in table, "dangling_ref")
    return table[identity]


def by(rows, field):
    return {k: row for (k,), row in index(rows, (field,)).items()}


def objects(data):
    return {(kind, i): row for kind, (name, field, _) in TYPES.items()
            for i, row in by(data[name], field).items()}


def accessible(source):
    return source and source["available"] == "yes" and source["access_scope"] != "unknown"


def evidence(data, runs):
    sources = index(data["sources"], SOURCE)
    synthetic = data["plan"]["evidence_kind"] == "synthetic"
    for src in sources.values():
        explain(src)
        access, scope = src["access_scope"], src["disclosure_scope"]
        require((access == "synthetic") == synthetic and (scope == "synthetic") == synthetic
                and (scope != "public" or access == "public"), "invalid_scope")
        if src["available"] == "yes":
            require(accessible(src) and src["raw_path"] and src["retrieved_at"],
                    "unsupported_evidence")
    citations = by(data["citations"], "citation_id")
    for c in citations.values():
        explain(c)
        run = lookup(runs, c["run_id"])
        require(c["display_status"] != "displayed" or run["citation_observable"] != "no",
                "invalid_state")
        if c["evidence_id"]:
            lookup(sources, key(c, SOURCE))
    return sources, citations


def labels(row, run, query):
    eligible = query["recommendation_eligible"]
    rec = row["recommendation"]
    require((eligible == "no") == (rec == "not_applicable")
            and not (eligible == "unknown" and rec == "none")
            and (rec not in ("explicit", "conditional") or row["mention"] == "yes"),
            "invalid_label")
    if run["capture_complete"] != "yes":
        require(row["claim_inventory_complete"] != "yes"
                and row["citation_audit_complete"] != "yes", "invalid_label")
    if run["citation_observable"] != "yes":
        require(row["citation_audit_complete"] != "yes", "invalid_label")


def applies(gold, run, query):
    start, end = validity(gold)
    t = utc(run["timestamp"])
    return (gold["validity_state"] == "yes" and start <= t and (not end or t < end)
            and (not gold["market"] or gold["market"] == query["market"])
            and (not gold["channel_scope"] or gold["channel_scope"] == query["constraints"]))


def _fact_identities(claims, runs, queries, slots, gold, conditions):
    """Check human keys in this view without inferring synonyms or changing records."""
    known = {}
    comparable = {}

    def bind(table, identity, value):
        if table.setdefault(identity, value) != value:
            raise Failure("conflict", field="semantic_key")

    for claim in claims:
        name = claim["semantic_key"]
        # Bind known components independently. An unresolved row must neither
        # identify an unknown subject nor hide a conflict between later rows.
        body = encode(list(key(claim, ("predicate", "value", "qualifiers"))))
        bind(known, (name, "body"), body)
        entity = key(claim, ENTITY)
        if claim["entity_id"] is not None:
            bind(known, (name, "entity"), entity)
        unit = claim["unit"]
        unit_known = unit is not None or claim["uncertainty_reasons"]["unit"]["kind"] == "not_applicable"
        if unit_known:
            bind(known, (name, "unit"), unit)
        if not unit_known or claim["entity_id"] is None:
            continue

        rid = claim["run_id"]
        run, query = runs[rid], queries[rid]
        gid = claim["gold_snapshot_id"]
        if gid is not None and not applies(gold[gid], run, query):
            continue
        condition = conditions[slots[run["slot_id"]]["condition_id"]]
        group = (*key(query, ("core_query_id", "query_id", "query_version")),
                 condition["condition_id"], condition["window_id"])
        # An applicable snapshot pins the version and common validity period.
        # Without Gold, only compare observations at the same UTC instant.
        instant = utc(run["timestamp"]) if gid is None else None
        identity = (group, gid, instant, entity, body, unit)
        bind(comparable, identity, name)


def facts(data, runs, queries, slots, gold, sources, files):
    claims = by(data["claim_instances"], "claim_instance_id")
    entities = index(data["plan"]["entities"], ENTITY)
    index(claims.values(), ("run_id", "semantic_key"))
    seen = set()
    grouped = {}
    for c in claims.values():
        grouped.setdefault(c["run_id"], []).append(c)
    for rid, group in grouped.items():
        run = lookup(runs, rid)
        text = files[run["raw_path"]].decode("utf8")
        for c in group:
            fact = encode(list(key(c, ("run_id", *ENTITY, "predicate", "value", "unit", "qualifiers"))))
            require(fact not in seen, "duplicate_claim")
            seen.add(fact)
            if c["entity_id"]:
                lookup(entities, key(c, ENTITY))
            index(c["spans"], ("start", "end"))
            for span in c["spans"]:
                a, b = int(span["start"]), int(span["end"])
                require(0 <= a < b <= len(text) and text[a:b] == span["quote"], "invalid_span")
            refs = [lookup(sources, key(ref, SOURCE)) for ref in c["verification_source_refs"]]
            label = c["factual_label"]
            definite = label in ("correct", "incorrect", "outdated")
            gid = c["gold_snapshot_id"]
            if gid:
                g = lookup(gold, gid)
                require(key(g, ENTITY) == key(c, ENTITY) and g["predicate"] == c["predicate"],
                        "invalid_gold")
                start, end = validity(g)
                instant = utc(run["timestamp"])
                require((not start or start <= instant) and (not end or instant < end)
                        and (not g["market"] or g["market"] == queries[rid]["market"]),
                        "invalid_gold")
                if definite:
                    require(applies(g, run, queries[rid]), "invalid_gold")
                if label == "correct":
                    for field in ("value", "unit", "qualifiers"):
                        require(encode(g[field]) == encode(c[field]), "unsupported_judgment")
            elif definite:
                require(c["entity_id"] and any(accessible(src) for src in refs),
                        "unsupported_judgment")
            require((label == "outdated") == (c["freshness_label"] == "outdated"),
                    "invalid_label")
    _fact_identities(claims.values(), runs, queries, slots, gold,
                     by(data["plan"]["conditions"], "condition_id"))
    correct = {(c["run_id"], c["gold_snapshot_id"]) for c in claims.values()
               if c["factual_label"] == "correct"}
    coverage = index(data["expected_coverage"], ("run_id", "gold_snapshot_id"))
    for (rid, gid), row in coverage.items():
        run = lookup(runs, rid)
        slot = slots[run["slot_id"]]
        state = row["match_state"]
        require(gid in slot["gold_snapshot_ids"], "invalid_gold")
        if not applies(gold[gid], run, queries[rid]):
            require(state == "unknown", "invalid_gold")
        require((rid, gid) not in correct or state == "correct", "invalid_match")
        ids = row["claim_instance_ids"]
        require(state != "missing" or not ids, "invalid_match")
        for identity in ids:
            c = lookup(claims, identity)
            require(c["run_id"] == rid and c["gold_snapshot_id"] == gid, "invalid_match")
            require(c["factual_label"] in {"correct": {"correct"},
                    "incorrect": {"incorrect", "outdated"},
                    "unknown": {"unsupported", "ambiguous"}}[state], "invalid_match")
    return claims, coverage


def links(data, claims, citations, sources):
    edges = by(data["claim_evidence_links"], "link_id")
    index(edges.values(), ("run_id", "claim_instance_id", "citation_id"))
    for edge in edges.values():
        c = lookup(claims, edge["claim_instance_id"])
        cite = lookup(citations, edge["citation_id"])
        require(cite["run_id"] == c["run_id"] == edge["run_id"], "cross_run")
        require(cite["display_status"] == "displayed" and key(cite, SOURCE) == key(edge, SOURCE),
                "unsupported_evidence")
        if edge["relation_label"] != "unknown":
            require(accessible(sources.get(key(edge, SOURCE))) and edge["source_locator"],
                    "unsupported_evidence")
    for joint in data["joint_support"]:
        for lid in joint["link_ids"]:
            edge = lookup(edges, lid)
            require(edge["run_id"] == joint["run_id"]
                    and edge["claim_instance_id"] == joint["claim_instance_id"]
                    and accessible(sources.get(key(edge, SOURCE))) and edge["source_locator"],
                    "invalid_joint")
            if joint["state"] == "sufficient":
                require(edge["relation_label"] in ("supports", "partially_supports"), "invalid_joint")


def populations(data, gold, sources, need):
    rules = by(data["plan"]["demand_rules"], "core_query_id")
    decisions = by(data["demand_assessments"], "core_query_id")
    for core, row in decisions.items():
        lookup(rules, core)
        refs = [lookup(sources, key(r, SOURCE)) for r in row["evidence_refs"]]
        if row["achieved"] == "yes":
            require(any(accessible(s) for s in refs), "unsupported_evidence")
    for core in rules.keys() - decisions.keys():
        need(("demand_rule", core, "assessment"), ("study", data["plan"]["study_id"],
                                                    "demand_assessments"))
    state = data["governance_population_state"]
    reviews = data["governance_reviews"]
    as_of = data["governance_as_of"]
    require(state != "no" or not reviews, "invalid_state")
    if reviews:
        require(as_of, "invalid_state")
    if state == "yes":
        if not as_of:
            need(("study", data["plan"]["study_id"], "governance_as_of"))
        if not reviews:
            need(("study", data["plan"]["study_id"], "governance_reviews"))
    seen = set()
    for r in reviews:
        g = lookup(gold, r["gold_snapshot_id"])
        identity = g["claim_id"], g["claim_version"]
        require(identity not in seen, "duplicate_key")
        seen.add(identity)
        require(as_of and utc(r["as_of"]) == utc(as_of), "invalid_state")
        limit, target, done = (r[k] for k in
                               ("next_review_at", "review_for_deadline", "review_completed_at"))
        status = r["review_state"]
        require((not target or limit and utc(target) == utc(limit))
                and (status == "complete") == bool(done)
                and (not done or utc(done) <= utc(as_of)), "invalid_state")
        if status in ("complete", "incomplete"):
            require(limit and target, "invalid_state")
        if limit and r["monitored"] == r["active"] == "yes":
            require(status != "not_applicable", "invalid_state")


def pending_scope(data, files):
    """Current object references plus retained v1 work and revision tasks."""
    plan = data["plan"]
    allowed = {("study", plan["study_id"])}
    for group, table, field in (
        (plan, "entity", "entity_id"), (plan, "query", "query_id"),
        (plan, "slot", "slot_id"), (plan, "condition", "condition_id"),
        (plan, "demand_rule", "core_query_id"), (data, "run", "run_id"),
        (data, "source", "evidence_id"), (data, "citation", "citation_id"),
    ):
        plural = {"entity": "entities", "query": "queries"}.get(table, table + "s")
        allowed.update((table, r[field]) for r in group[plural])
    allowed.update(("gold", g["gold_snapshot_id"]) for g in plan["gold_snapshots"])
    allowed.update(objects(data))
    if data["migration_ref"]:
        from .contract import loads

        original = loads(files[data["migration_ref"]])
        allowed.update((p["object_type"].lower(), p["object_id"]) for p in original["pending_items"])
    return allowed


def _unfinished(value):
    if isinstance(value, list):
        return any(_unfinished(row) for row in value)
    if isinstance(value, dict):
        return (any(item["kind"] == "pending" for item in value.get("uncertainty_reasons", {}).values())
                or any(_unfinished(child) for field, child in value.items()
                       if field != "uncertainty_reasons"))
    return False


def validate_view(data, files):
    plan = data["plan"]
    slots = by(plan["slots"], "slot_id")
    gold = by(plan["gold_snapshots"], "gold_snapshot_id")
    questions = index(plan["queries"], ("query_id", "query_version"))
    runs = {r["run_id"]: r for r in data["runs"] if r["run_status"] in VALID}
    queries = {rid: questions[key(slots[r["slot_id"]], ("query_id", "query_version"))]
               for rid, r in runs.items()}
    todo = data["pending_items"]
    index(todo, ("pending_id",))
    pending = set()
    allowed = pending_scope(data, files) if todo else set()
    if not todo:
        require(not _unfinished(data), "analysis_incomplete")
    for p in todo:
        require((p["object_type"].lower(), p["object_id"]) in allowed, "dangling_ref")
        explain(p)
        pending.add((p["object_type"].lower(), p["object_id"], p["field"]))

    def need(*choices):
        require(any(choice in pending for choice in choices), "analysis_incomplete")

    study = plan["study_id"]
    require(plan["license_note"].strip(), "invalid_scope")
    for sid in slots.keys() - {r["slot_id"] for r in data["runs"]}:
        need(("slot", sid, "run"))
    sources, citations = evidence(data, runs)
    for (kind, identity), row in objects(data).items():
        explain(row)
        for field in ("annotation_version", "assessment_version"):
            if field in row:
                require(row[field] == data["annotation_version"], "conflict")
        if "run_id" in row:
            lookup(runs, row["run_id"])
        for field, why in row["uncertainty_reasons"].items():
            if why["kind"] == "pending":
                need((kind, identity, field), ("run", row.get("run_id"), field))
    annotations = by(data["run_annotations"], "run_id")
    for rid, run in runs.items():
        require(run["raw_path"] in files and run["selected_attempt_id"], "invalid_state")
        row = annotations.get(rid)
        missing = ("run", rid, "run_annotation"), ("run", rid, "run_annotations")
        if not row or row["review_state"] == "draft":
            need(*missing)
        if row:
            require(row["rubric_version"] == plan["analysis_policy"]["rubric_version"],
                    "invalid_label")
            labels(row, run, queries[rid])
            for field in ("citation_audit_complete", "claim_inventory_complete"):
                if row[field] == "no" and row["uncertainty_reasons"][field]["kind"] != "inaccessible":
                    need(("run", rid, field), ("run", rid, "citations" if field.startswith("citation")
                                              else "run_annotation"))
    claims, coverage = facts(data, runs, queries, slots, gold, sources, files)
    for rid, run in runs.items():
        slot = slots[run["slot_id"]]
        for gid in slot["gold_snapshot_ids"]:
            if (rid, gid) not in coverage:
                need(("run", rid, "expected_coverage"), ("run", rid, "run_annotation"),
                     ("run", rid, "run_annotations"), ("slot", slot["slot_id"], "expected_facts_state"))
    links(data, claims, citations, sources)
    populations(data, gold, sources, need)
    explain(data)
    for field, reason in data["uncertainty_reasons"].items():
        if reason["kind"] == "pending":
            need(("study", study, field), ("study", study, "governance_population_state"))
    for name, rows in (("source", sources.values()), ("citation", citations.values())):
        for row in rows:
            for field, reason in row["uncertainty_reasons"].items():
                if reason["kind"] == "pending":
                    need((name, row.get("citation_id", row.get("evidence_id")), field))
