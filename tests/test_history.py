"""Synthetic relationship and replay tests. No third-party schema or fixture."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from geo_eval.contract import loads
from geo_eval.history import differences, replay, revise
from geo_eval.legacy import MIGRATION, ORIGINAL, migrate
from geo_eval.legacy_contract import CORE, SCHEMA
from geo_eval.operations import validate, import_runs
from geo_eval.storage.manifest import manifest
from geo_eval.transfers import migrate_v1, revise_migrated_plan
from geo_eval.validation.diagnostics import Failure
from test_storage import Local, digest, inventory


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


START = "2024-03-01T01:00:00Z"
END = "2024-03-03T02:00:00Z"
STATES = "success error timeout refusal inaccessible zero_result not_run".split()
TEXT = "紙 17\r\n".encode()
# Stand-in for the structural layer only. A real input must pass the production pin.
STUB = b'{"type":"object","required":["study_id"]}'


def fixture():
    one = "1.0.0"
    q = dict(query_id="Ask", query_version=one, language="zh", intent="ink",
             query_text="纸张的标号？", target_entity_id="Paper")
    c = dict(condition_id="Ink", platform="Synthetic", model_or_mode="toy",
             region="lab", language="zh", account_alias="A", session_state="unknown",
             memory_state="unknown", authorization_state="not_applicable", interface="synthetic",
             configuration_note="Paper simulation", platform_version=None)
    g = dict(gold_snapshot_id="Number", claim_id="PaperNumber", claim_version=one,
             entity_id="Paper", predicate="number", value="17", qualifiers="sample",
             valid_from=START, valid_to=END)
    plan = dict(study_id="PaperLab", schema_version=one, protocol_version=one, window_start=START,
                window_end=END, queries=[q], conditions=[c], slots=[], gold_snapshots=[g])
    runs = []
    files = {name: b"synthetic" for name in CORE}
    files[SCHEMA] = STUB
    files["protocol.md"] = b"Fictional paper market West, uncoated only."
    for i, state in enumerate(STATES, 1):
        slot = "S" + str(i)
        plan["slots"].append(dict(slot_id=slot, query_id="Ask", query_version=one,
                                  condition_id="Ink", replicate_id=i, gold_snapshot_ids=["Number"]))
        path = None
        if state in ("success", "zero_result", "refusal"):
            path = f"raw/paper{i}.txt"
            files[path] = TEXT
        runs.append(dict(slot_id=slot, run_id="R" + str(i), run_status=state, raw_path=path,
                         timestamp=START if i < 7 else None, failure_reason=None if i == 1 else state))
    label = dict(annotation_id="Label", annotation_version=one, annotator_alias="writer",
                 mention="no", reason="No reference", run_id="R1")
    data = dict(plan, data_version="3.0.1", annotation_version=one, evidence_kind="synthetic",
                disclosure_scope="synthetic", license_note="fictional", analysis_version=one,
                runs=runs, citations=[], sources=[], annotations=[label], claim_evidence_links=[])
    files["dataset.json"] = compact(data)

    def rate(a, b):
        return dict(numerator=a, denominator=b, value=a/b)

    files["expected-summary.json"] = compact(dict(
        study_id="PaperLab", evidence_kind="synthetic", data_version="3.0.1", analysis_version=one,
        planned=7, attempted=6, status_counts=dict.fromkeys(STATES, 1),
        mention_labels={"yes": 0, "no": 1, "unknown": 0}, attempt_coverage=rate(6, 7),
        known_label_coverage=rate(1, 1), conditional_mention_rate=rate(0, 1),
        citation_records=0, claim_evidence_links=0))
    return files, digest(compact(plan))


def change(parent, field="market", value="West"):
    plan = loads(parent["plan.json"])
    query = plan["queries"][0]
    query[field] = value
    query["uncertainty_reasons"].pop(field, None)
    return compact(plan)


def update(parent, spec, number="1.1.0", expected=None, read=None):
    return revise(parent, spec, number, expected or digest(spec), "Reader",
                  "See retained protocol.md, original fictional scope", END, read)


class Historical(unittest.TestCase):
    def setUp(self):
        self.files, self.anchor = fixture()
        self.enterContext(patch("geo_eval.legacy_contract.PIN", digest(STUB)))
        self.parent = migrate(self.files, manifest(self.files), self.anchor, "1.0.0")

    def test_diagnostics(self):
        info = loads(self.parent[MIGRATION])
        self.assertEqual(info["source_versions"]["data_version"], "3.0.1")
        self.assertEqual(info["original_v1_plan_digest"], self.anchor)
        self.assertEqual(info["diagnostics"], loads(self.files["expected-summary.json"]))
        self.assertEqual(info["original_manifest_sha256"], digest(manifest(self.files)))
        self.assertEqual(self.parent[ORIGINAL], self.files["dataset.json"])
        self.assertEqual(replay(self.parent, None), "unanchored")

    def test_seven_states(self):
        data = loads(self.parent["dataset.json"])
        self.assertEqual([r["run_status"] for r in data["runs"]], STATES)
        self.assertEqual(len(data["attempts"]), 6)
        for run, attempt in zip(data["runs"], data["attempts"]):
            self.assertEqual(attempt["attempt_no"], 1)
            self.assertEqual(attempt["attempt_id"], run["selected_attempt_id"])
            for field in ("raw_sha256", "timestamp", "slot_id", "failure_reason", "raw_path"):
                self.assertEqual(attempt[field], run[field])
        self.assertIsNone(data["runs"][-1]["selected_attempt_id"])
        self.assertEqual(self.parent["raw/paper1.txt"], TEXT)
        self.assertEqual(data["attempts"][0]["raw_sha256"], digest(TEXT))
        self.assertEqual(data["attempts"][0]["capture_complete"], "unknown")

    def test_unknown(self):
        data = loads(self.parent["dataset.json"])
        plan = data["plan"]
        self.assertEqual(plan["gold_snapshots"][0]["value"], "17")
        self.assertIsNone(plan["queries"][0]["market"])
        self.assertEqual(plan["queries"][0]["recommendation_eligible"], "unknown")
        self.assertFalse(plan["entities"][0]["aliases"])
        self.assertFalse(plan["risk_rules"] or plan["demand_rules"] or data["claim_instances"])
        self.assertTrue(data["pending_items"])
        self.assertEqual(plan["anchor_origin"], "historical_migration")

    def test_tampered(self):
        for name in ("raw/paper1.txt", SCHEMA, "dataset.json", "expected-summary.json"):
            with self.assertRaises(Failure):
                migrate(dict(self.files, **{name: b"bad"}), manifest(self.files), self.anchor, "1.0.0")
        for anchor in ("0"*64, None):
            with self.assertRaises(Failure):
                migrate(self.files, manifest(self.files), anchor, "1.0.0")
        files = dict(self.files, **{"expected-summary.json": b"{}"})
        with self.assertRaises(Failure):
            migrate(files, manifest(files), self.anchor, "1.0.0")

    def test_cross_object_failures(self):
        for changes in (dict(run_id="R2"), dict(slot_id="S7"), dict(timestamp=END),
                        dict(raw_path=None), dict(failure_reason="error")):
            data = loads(self.files["dataset.json"])
            data["runs"][0].update(changes)
            files = dict(self.files, **{"dataset.json": compact(data)})
            with self.assertRaises(Failure):
                migrate(files, manifest(files), self.anchor, "1.0.0")

    def test_chain(self):
        second = update(self.parent, change(self.parent))
        third = update(second, change(second, "constraints", "uncoated"), "1.10.0")
        self.assertEqual(replay(third, digest(third["plan.json"])), "historical_migration")
        for old, new in ((self.parent, second), (second, third)):
            a, b = [loads(files["dataset.json"]) for files in (old, new)]
            for name in ("runs", "attempts", "migration_ref", "citations", "sources"):
                self.assertEqual(a[name], b[name])
            self.assertEqual(a["plan"]["slots"], b["plan"]["slots"])
            self.assertGreater(len(b["pending_items"]), len(a["pending_items"]))
            item = loads(new[b["plan_revision_ref"]])
            self.assertEqual(item["previous_revision_ref"], a["plan_revision_ref"])
            self.assertEqual(new[item["previous_plan_ref"]], old["plan.json"])
            self.assertEqual(item["parent_manifest_sha256"], digest(manifest(old)))
            self.assertEqual(item["previous_plan_digest"], digest(old["plan.json"]))
            self.assertEqual(item["new_plan_digest"], digest(new["plan.json"]))
            self.assertEqual(item["original_v1_plan_digest"], self.anchor)
            self.assertEqual(item["changed_fields"], sorted(set(item["changed_fields"])))
            self.assertTrue(all(new[k] == old[k] for k in old if k not in ("plan.json", "dataset.json")))

    def test_pointers(self):
        self.assertEqual(list(differences({"a~/b": [0]}, {"a~/b": [2]})), ["/a~0~1b/0"])
        v = update(self.parent, change(self.parent))
        ref = loads(v["dataset.json"])["plan_revision_ref"]
        self.assertEqual(loads(v[ref])["changed_fields"],
                         ["/queries/0/market", "/queries/0/uncertainty_reasons/market"])

    def test_bad_chain(self):
        v = update(self.parent, change(self.parent))
        ref = loads(v["dataset.json"])["plan_revision_ref"]
        for changes in (dict(previous_revision_ref=ref), dict(original_v1_plan_digest="0"*64),
                        dict(parent_manifest_sha256="1"*64), dict(changed_fields=["/other"])):
            bad = {**v, ref: compact(dict(loads(v[ref]), **changes))}
            with self.assertRaises(Failure):
                replay(bad, None)
        for key in (MIGRATION, ORIGINAL, "raw/paper1.txt"):
            with self.assertRaises(Failure):
                replay({**v, key: b"{}"}, None)

    def test_version_and_anchors(self):
        for number in ("1.0.0", "0.9.9"):
            with self.assertRaises(Failure):
                update(self.parent, change(self.parent), number)
        with self.assertRaises(Failure):
            update(self.parent, change(self.parent), expected="0"*64)
        with self.assertRaises(Failure):
            replay(self.parent, "0"*64)

    def test_forbidden_fields(self):
        plan = loads(self.parent["plan.json"])
        for name, field, value in [
                ("queries", "query_text", "rewritten"), ("queries", "recommendation_eligible", "yes"),
                ("queries", "variant_id", "other"), ("slots", "replicate_id", 11),
                ("conditions", "window_end", "2024-03-02T02:00:00Z"),
                ("gold_snapshots", "value", 17), ("gold_snapshots", "claim_version", "2.0.0")]:
            bad = deepcopy(plan)
            bad[name][0][field] = value
            bad[name][0]["uncertainty_reasons"].pop(field, None)
            with self.subTest(field=field), self.assertRaises(Failure):
                update(self.parent, compact(bad))
        for changes in (dict(anchor_origin="prospective"), dict(slots=plan["slots"][:-1]),
                        dict(analysis_policy=dict(plan["analysis_policy"], rubric_version="2.0.0"))):
            with self.assertRaises(Failure):
                update(self.parent, compact(dict(plan, **changes)))

    def test_frozen_semantics(self):
        for changes in (dict(bundle_state="frozen", pending_items=[]), dict(claim_instances=[{}])):
            bad = dict(self.parent)
            bad["dataset.json"] = compact(dict(loads(bad["dataset.json"]), **changes))
            with self.assertRaises(Failure):
                replay(bad, None)

    def test_pending_fields(self):
        plan = loads(self.parent["plan.json"])
        plan["entities"][0].update(canonical_name="Paper Lab", aliases=["Paper Ink"])
        condition = plan["conditions"][0]
        condition["platform_version"] = "local"
        del condition["uncertainty_reasons"]["platform_version"]
        spec = compact(plan)
        result = update(self.parent, spec)
        self.assertEqual(replay(result, digest(spec)), "historical_migration")
        with self.assertRaises(Failure):
            update(result, self.parent["plan.json"], "2.0.0")

    def test_risk_threshold_insertion(self):
        from test_fixture import fixture as prospective
        plan = loads(self.parent["plan.json"])
        risk = prospective()["risk_rules"][0]
        risk["critical_claim_ids"] = ["PaperNumber"]
        risk["thresholds"][0]["limit"] = "0.1"
        plan["risk_rules"].append(risk)
        with self.assertRaises(Failure):
            update(self.parent, compact(plan))

    def test_no_rewrite_of_established_scope(self):
        second = update(self.parent, change(self.parent))
        with self.assertRaises(Failure):
            update(second, change(second, value="East"), "1.2.0")


class HistoryStorage(Local):
    def setUp(self):
        super().setUp()
        files, anchor = fixture()
        for name, body in files.items():
            self.ws.write("old/" + name, body)
        self.ws.write("old/manifest.sha256", manifest(files))
        self.args = self.ws, "old", "migrated", "1.0.0", anchor

    def test_unpinned_schema(self):
        self.denied(4, migrate_v1, *self.args)

    @patch("geo_eval.legacy_contract.PIN", digest(STUB))
    def test_gold_mapping_assets(self):
        migrate_v1(*self.args)
        plan = (self.root/"migrated/plan.json").read_bytes()
        obj = loads(plan)
        gold = obj["gold_snapshots"][0]
        name = "provenance/ledger.txt"
        gold.update(source_matrix_version="0.1.0", source_claim_version_original=2,
                    provenance_ref=name)
        for key in ("source_matrix_version", "source_claim_version_original"):
            del gold["uncertainty_reasons"][key]
        self.ws.write("new", compact(obj))
        args = (self.ws, "migrated", "new", "child", "1.1.0", "Reader", "Ledger mapping",
                END, digest(plan), digest(compact(obj)))
        self.denied(4, revise_migrated_plan, *args)
        self.denied(4, revise_migrated_plan, *args, "../ledger")
        evidence = b"Fictional manual ledger: PaperNumber version 2, Claim Matrix 0.1.0"
        self.ws.write("support/" + name, evidence)
        self.assertEqual(revise_migrated_plan(*args, "support"), "created")
        self.assertEqual((self.root/"child"/name).read_bytes(), evidence)
        self.assertEqual(validate(self.ws, "child", args[-1]), "historical_migration")
        folder = self.root/"child"
        (folder/name).write_bytes(b"changed")
        files = {p.relative_to(folder).as_posix(): p.read_bytes()
                 for p in folder.rglob("*") if p.is_file() and p.name != "manifest.sha256"}
        (folder/"manifest.sha256").write_bytes(manifest(files))
        self.denied(4, validate, self.ws, "child", args[-1])

    @patch("geo_eval.legacy_contract.PIN", digest(STUB))
    def test_migrate_no_op(self):
        before = inventory(self.root/"old")
        self.assertEqual(migrate_v1(*self.args), "created")
        self.assertEqual(migrate_v1(*self.args), "no_op")
        self.denied(3, migrate_v1, self.ws, "old", "same", "1.0.0", self.args[-1])
        self.assertEqual(before, inventory(self.root/"old"))

    @patch("geo_eval.legacy_contract.PIN", digest(STUB))
    def test_revise_protection(self):
        migrate_v1(*self.args)
        before = inventory(self.root/"migrated")
        plan = (self.root/"migrated/plan.json").read_bytes()
        spec = change({"plan.json": plan})
        self.ws.write("new", spec)
        args = self.ws, "migrated", "new", "child", "1.0.1", "Reader", "Original protocol", END
        for a, b in (("0"*64, digest(spec)), (digest(plan), "0"*64), (None, None)):
            self.denied(4, revise_migrated_plan, *args, a, b)
        for code in ("created", "no_op"):
            self.assertEqual(revise_migrated_plan(*args, digest(plan), digest(spec)), code)
        self.assertEqual(validate(self.ws, "child", digest(spec)), "historical_migration")
        self.assertEqual(before, inventory(self.root/"migrated"))
        self.create()
        self.denied(3, revise_migrated_plan, self.ws, "v1", *args[2:], digest(plan), digest(spec))
        self.denied(3, import_runs, self.ws, "v1", "new", "jsonl", "other", "2.0.0",
                    digest(self.spec), None, "migrated")
