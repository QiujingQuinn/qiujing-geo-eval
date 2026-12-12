"""Original synthetic swatch protocol, already in canonical array order."""

import csv
import io
import json


def fixture():
    v = "1.2.3"
    start, end = "2026-02-01T00:00:00Z", "2026-02-02T00:00:00Z"

    def record(**fields):
        return dict(**fields, uncertainty_reasons={})

    entity = record(entity_id="Ink", entity_version=v, canonical_name="Fictional Ink",
                    aliases=["Blue", "Cyan"], scope_note="paper", identity_rules="exact")
    query = record(query_id="Color", query_version=v, core_query_id="Hue",
                   query_text='  蓝🫐 "e\u0301"\r\n?', intent="test", query_class="other",
                   target_entity_id="Ink", target_entity_version=v, language="zh",
                   market="Lab", variant_id="Plain", recommendation_eligible="no",
                   demand_source="manual", constraints="paper")
    condition = record(condition_id="Bench", platform="Imaginary", model_or_mode="Dry",
                       platform_version="4", region="Lab", language="zh", account_alias="Bot",
                       session_state="new", memory_state="off", authorization_state="granted",
                       interface="synthetic", configuration_note="no service", window_id="Day",
                       window_start=start, window_end=end)
    slots = [record(slot_id=f"Tile{i}", query_id="Color", query_version=v, condition_id="Bench",
                    replicate_id=i, gold_snapshot_ids=["G1", "G2"], expected_facts_state="yes",
                    target_source_set_id="Catalog", risk_rule_id="Check") for i in (1, 2)]
    gold = [record(gold_snapshot_id=f"G{i}", claim_id=f"Shade{i}", claim_version=v,
                   entity_id="Ink", entity_version=v, predicate=f"shade{i}", value=700+i,
                   unit="swatch", qualifiers="paper", market="Lab", channel_scope=None,
                   valid_from=start, valid_to=end, validity_state="yes",
                   source_claim_version_original=None, source_matrix_version=None,
                   provenance_ref=f"provenance/shade{i}.json") for i in (1, 2)]
    for g in gold:
        g["uncertainty_reasons"] = {
            name: dict(kind="not_applicable", reason="Local unscoped swatch.")
            for name, value in g.items() if value is None}
    sources = record(set_id="Catalog", exact_hosts=["a.invalid", "b.invalid"],
                     exact_urls=["https://b.invalid/1", "https://b.invalid/2"],
                     match_policy="exact_host_or_url", redirect_policy="displayed_only")
    demand = record(core_query_id="Hue", weight="2", criterion="Identify the ink")
    metrics = ["accuracy.factual_accuracy", "visibility.weighted_visibility"]
    risk = record(risk_rule_id="Check", critical_claim_ids=["Shade1", "Shade2"],
                  thresholds=[record(metric_id=m, operator="gte", limit="0.8",
                                     accepted_measure="exact") for m in metrics],
                  applicable_metrics=metrics, criteria_note="invented")
    policy = dict(analysis_version=v, rubric_version=v,
                  appearance_weights=dict(absent="0", passing="0.3", substantive="1"),
                  retry_policy="first_attempt", waiting_limit_seconds=30,
                  independence="not_assumed", independence_reason="shared paper",
                  group_keys=["core_query_id", "query_id", "query_version",
                              "condition_id", "window_id"],
                  window_weighting="equal", macro_weighting="equal_core_query")
    return record(study_id="Pigment", schema_version="2.0.0", protocol_version=v,
                  evidence_kind="synthetic", disclosure_scope="synthetic", license_note="CC0",
                  window_start=start, window_end=end, entities=[entity], queries=[query],
                  conditions=[condition], slots=slots, gold_snapshots=gold,
                  target_source_sets=[sources], demand_rules=[demand], demand_population_state="yes",
                  risk_rules=[risk], analysis_policy=policy, anchor_origin="prospective")


def compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def queries_csv(query):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(query)
    writer.writerow([json.dumps(v) if isinstance(v, dict) else v for v in query.values()])
    return out.getvalue().encode("utf-8-sig")
