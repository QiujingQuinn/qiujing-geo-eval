"""Deterministic historical projection. Unadjudicated v1 records stay in provenance."""

from .contract import loads
from .drafts import INITIAL, VALID, prefix, version
from .exchange import digest, document, explain, pending, require
from .legacy_contract import KEYS, RELEASE_ANCHOR, verify
from .planner import encode, prepare
from .planner.relations import STATES, key
from .validation.diagnostics import VERSION

MIGRATION = "provenance/migration.json"
CONTROL = "provenance/v1-manifest.sha256"
ORIGINAL = "provenance/v1-dataset.json"
MISSING = "Not established by the retained v1 record."
PLACEHOLDER = "Identifier only. Identity and aliases await review."


def retained(name):
    if name.startswith("raw/"):
        return name
    if name == "dataset.json":
        return ORIGINAL
    return "provenance/v1-" + name.replace("/", "-") + ".bin"


def _plan(data):
    # These rules describe the new working draft only, never the old protocol.
    policy = dict(analysis_version=INITIAL, rubric_version=INITIAL,
                  appearance_weights=dict(absent="0", passing="0.5", substantive="1"),
                  retry_policy="first_attempt", waiting_limit_seconds=None,
                  independence="unknown", independence_reason=MISSING,
                  group_keys=["core_query_id", "query_id", "query_version",
                              "condition_id", "window_id"],
                  window_weighting="equal", macro_weighting="equal_core_query")
    window = {k: data[k] for k in ("window_start", "window_end")}
    ids = {q["target_entity_id"] for q in data["queries"]}
    ids.update(g["entity_id"] for g in data["gold_snapshots"])

    def row(**fields):
        return explain(fields, *STATES, reason=MISSING)

    entities = [row(entity_id=name, entity_version=INITIAL, canonical_name=name, aliases=[],
                    scope_note=PLACEHOLDER, identity_rules=PLACEHOLDER) for name in sorted(ids)]
    queries = [row(**q, core_query_id=q["query_id"], variant_id=q["query_id"],
                   target_entity_version=INITIAL, query_class="unknown", market=None,
                   recommendation_eligible="unknown", constraints=None, demand_source=None)
               for q in data["queries"]]
    conditions = [row(**c, **window, window_id="W1") for c in data["conditions"]]
    slots = [row(**s, expected_facts_state="unknown", target_source_set_id=None,
                 risk_rule_id=None) for s in data["slots"]]
    gold = [row(**g, unit=None, market=None, channel_scope=None, validity_state="unknown",
                entity_version=INITIAL, provenance_ref=ORIGINAL,
                source_matrix_version=None, source_claim_version_original=None)
            for g in data["gold_snapshots"]]
    plan = row(**window, study_id=data["study_id"], schema_version=VERSION,
               protocol_version=data["protocol_version"], license_note=data["license_note"],
               evidence_kind="synthetic" if data["evidence_kind"] == "synthetic" else "actual",
               disclosure_scope=data["disclosure_scope"], entities=entities, queries=queries,
               conditions=conditions, slots=slots, gold_snapshots=gold, analysis_policy=policy,
               demand_population_state="unknown", demand_rules=[], target_source_sets=[],
               risk_rules=[], anchor_origin="historical_migration")
    for field in ("independence", "waiting_limit_seconds"):
        plan["uncertainty_reasons"]["analysis_policy." + field] = dict(kind="unknown", reason=MISSING)
    return prepare(encode(plan))


def _observations(data, raw):
    runs, attempts, used = [], [], set()
    for r in data["runs"]:
        selected = None
        if r["run_status"] != "not_run":
            name = r["run_id"]
            selected = "A." + (name if len(name) <= 126 else digest(name.encode()))
            require(selected not in used, "conflict")
            used.add(selected)
        common = dict(raw_sha256=raw(r), capture_complete="unknown",
                      citation_observable="unknown", configuration_deviation=None)
        run = dict(r, **common, selected_attempt_id=selected)
        runs.append(explain(run, "capture_complete", "citation_observable", reason=MISSING))
        if selected:
            attempt = dict(common, attempt_id=selected, attempt_no=1, status=r["run_status"],
                           timestamp=r["timestamp"], slot_id=r["slot_id"], raw_path=r["raw_path"],
                           failure_reason=r["failure_reason"], retry_reason=None,
                           observed_condition_note=MISSING)
            attempts.append(explain(attempt, "capture_complete", "citation_observable", reason=MISSING))
    return runs, attempts


def _mapping(data, runs, plan):
    identities = []
    for table, fields in KEYS.items():
        for row in data[table]:
            identity = list(key(row, fields))
            asset = ORIGINAL if table in ("annotations", "claim_evidence_links") else table
            identities.append(dict(table=table, source=identity, target_table=asset, target=identity))
    for r in runs:
        if r["selected_attempt_id"]:
            identities.append(dict(table="runs", source=[r["run_id"]], target_table="attempts",
                                   target=[r["selected_attempt_id"]]))
    for e in plan["entities"]:
        identities.append(dict(table="entity_id", source=[e["entity_id"]], target_table="entities",
                               target=[e["entity_id"], e["entity_version"]]))
    return identities


def migrate(files, control, expected, number):
    version(number)
    data, summary = verify(files, control, expected)
    prepared = _plan(data)
    plan = loads(prepared.data)
    payload = {retained(name): body for name, body in files.items()}
    payload[CONTROL] = control
    todo = []

    def raw(row):
        path = row["raw_path"]
        return digest(files[path]) if path else None

    runs, attempts = _observations(data, raw)
    sources = [explain(dict(s, available="unknown", raw_sha256=raw(s),
                            provenance_ref=ORIGINAL, source_version_original=None),
                       "available", reason=MISSING) for s in data["sources"]]
    citations = [explain(dict(c, position=None, displayed_locator=None, final_url=None,
                              display_status="displayed"), reason=MISSING)
                 for c in data["citations"]]
    for e in plan["entities"]:
        pending(todo, "Entity", e["entity_id"], "identity_rules", PLACEHOLDER, ORIGINAL)
    for table, field in (("queries", "market"), ("slots", "expected_facts_state"),
                         ("gold_snapshots", "validity_state"), ("sources", "available"),
                         ("annotations", "mention"), ("claim_evidence_links", "answer_claim_text")):
        for row in data[table]:
            pending(todo, table, row[KEYS[table][0]], field,
                    "Review retained v1 record before any v2 adjudication.", ORIGINAL)
    for r in runs:
        if r["run_status"] in VALID:
            pending(todo, "Run", r["run_id"], "run_annotations",
                    "Manual annotation and atomic span review required.", ORIGINAL)

    draft = dict(plan=plan, data_version=number, parent_data_version=None, annotation_version=INITIAL,
                 plan_digest=prepared.digest, digest_algorithm="sha256-plan-v2",
                 bundle_state="draft", migration_ref=MIGRATION, plan_revision_ref=None,
                 runs=runs, attempts=attempts, sources=sources, citations=citations,
                 run_annotations=[], claim_instances=[], expected_coverage=[], claim_evidence_links=[],
                 joint_support=[], demand_assessments=[], governance_reviews=[], annotation_history=[],
                 governance_population_state="unknown", governance_as_of=None, pending_items=todo)
    draft = explain(draft, "governance_population_state", reason=MISSING)
    record = dict(study_id=prepared.study, contract_commit="dfe3a99169c61deabff53c551633fdbdc8b90039",
                  fixed_release_match=expected == RELEASE_ANCHOR,
                  source_versions={k: v for k, v in data.items() if k.endswith("_version")},
                  original_v1_plan_digest=expected, original_manifest_sha256=digest(control),
                  original_files={k: dict(sha256=digest(v), ref=retained(k)) for k, v in files.items()},
                  new_plan_digest=prepared.digest, new_data_version=number,
                  anchor_origin="historical_migration", diagnostics=summary,
                  identity_map=_mapping(data, runs, plan), pending_items=todo,
                  rules=["One variant and core per original query ID. W1 is the study window.",
                         "Retain IDs and text. Version 1.0.0 identifies provisional entities.",
                         "One first attempt per attempted run. No reconstructed retries.",
                         "Old annotations and links remain solely in the original dataset.",
                         "Draft policy defaults are retrospective and cannot establish pre-registration."])
    payload[MIGRATION] = encode(record)
    loads(payload[MIGRATION])
    payload[prefix(prepared.study, number) + ".json"] = encode(dict(migration_ref=MIGRATION))
    payload["plan.json"] = prepared.data
    payload["dataset.json"] = document("Dataset", draft)
    return payload
