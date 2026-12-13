"""Original, fictional exchange vectors with independent digest expectations."""

from copy import deepcopy
from decimal import Decimal
import json
import unittest
from unittest.mock import patch

from geo_eval.contract import loads
from geo_eval.matrix import sidecar, INPUT, MAPPING, LAYOUT
from geo_eval.operations import validate
from geo_eval.storage import locked
from geo_eval.storage.manifest import manifest
from geo_eval.transfers import claim_matrix_import
from geo_eval.validation.diagnostics import Failure
from test_storage import Local, digest, inventory
import test_cli


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=1).encode() + b"\r\n"


def example():
    key = dict(claim_id=" 鱼e\u0301 ", version=1)
    dates = dict(valid_from="2024-03-10", valid_to_exclusive="2024-03-11")
    claim = dict(**key, entity_id="鱼", predicate="cost", value=3, unit="shell",
                 qualifiers=dict(**dates, market="Sea", channel_scope="A", rare=True, size=1.25),
                 required_parts="entity predicate value unit market channel_scope interval rare size".split(),
                 status="verified", publication_status="approved", disclosable=True,
                 next_review_at="2024-04-01", owner="HIDDEN")
    first = dict(**dates, evidence_id="文1", evidence_key="stable", version=1,
                 origin_group="组", locator=" ", access_scope="internal", available=True)
    data = dict(schema_version=1, nature="fictional", as_of="2024-03-10",
                single_value_predicates=["cost"], claims=[claim, dict(claim, version=2, value=False)],
                evidence=[first, dict(first, version=2, evidence_id="文2", available=False)],
                claim_evidence=[dict(key, evidence_id=e, support_status="partial", reviewed=True,
                                     scope_match=True, covers=["value"]) for e in ("文1", "文2")],
                approved_sets=[dict(key, evidence_ids=["文1", "文2"], jointly_sufficient=True)],
                conflicts=[dict(key, state="resolved"), dict(key, version=2, state="open")],
                publications=[dict(key, content_id="pub", content_version=1, channel_id="sea")])
    config = dict(source_matrix_version="0.1.0", source_scope="synthetic", license_note="fictional",
                  evidence_kind="synthetic", date_basis="Declared local offsets, spring DST change",
                  source_sha256=digest(dump(data)),
                  entity_map=[dict(source_entity_id="鱼", entity_id="Fish", entity_version="1.0.0")],
                  day_boundaries=[dict(day=day, local_midnight=day + "T00:00:00" + offset)
                                  for day, offset in zip(dates.values(), ("-05:00", "-04:00"))])
    return data, config


def result(raw, config):
    return loads(sidecar(raw, dump(dict(config, source_sha256=digest(raw))))["sidecar.json"])


class Matrix(unittest.TestCase):
    def setUp(self):
        self.data, self.config = example()
        self.raw = dump(self.data)

    def test_all_original_bytes(self):
        payload = sidecar(self.raw, dump(self.config))
        self.assertEqual(set(payload), LAYOUT)
        self.assertEqual((payload[INPUT], payload[MAPPING]), (self.raw, dump(self.config)))
        obj = loads(payload["sidecar.json"])
        self.assertEqual(obj["mapping_sha256"], digest(payload[MAPPING]))
        self.assertEqual(obj["source_sha256"], digest(self.raw))
        self.assertFalse({"citations", "joint_support", "claim_evidence_links",
                          "governance_reviews"} & obj.keys())
        self.assertNotIn(b"HIDDEN", payload["sidecar.json"])
        self.assertEqual(obj["disclosure_scope"], "synthetic")

    def test_identity(self):
        obj = result(self.raw, self.config)
        a, b = obj["gold_candidates"]
        self.assertEqual(len(obj["identity_map"]), 7)
        name = self.data["claims"][0]["claim_id"]
        self.assertEqual(a["claim_id"], b["claim_id"])
        self.assertEqual(a["claim_id"], "CM.C." + digest(name.encode()))
        for i, g in enumerate((a, b), 1):
            pair = json.dumps([name, i], separators=(",", ":")).encode()
            self.assertEqual(g["gold_snapshot_id"], "CM.G." + digest(pair))
            self.assertEqual(g["source_claim_version_original"], i)
            self.assertEqual(g["claim_version"], f"{i}.0.0")
            self.assertEqual(g["validity_state"], "unknown")
        self.assertIs(b["value"], False)

    def test_no_normalization(self):
        self.data["claims"][1]["claim_id"] = " 鱼é "
        self.data["conflicts"][1]["claim_id"] = " 鱼é "
        a, b = result(dump(self.data), self.config)["gold_candidates"]
        self.assertNotEqual(a["claim_id"], b["claim_id"])

    def test_qualifiers_and_dates(self):
        g = result(self.raw, self.config)["gold_candidates"][0]
        q = self.data["claims"][0]["qualifiers"]
        self.assertEqual(g["qualifiers"], json.dumps(q, sort_keys=True, separators=(",", ":")))
        self.assertEqual((g["valid_from"], g["valid_to"]),
                         ("2024-03-10T00:00:00-05:00", "2024-03-11T00:00:00-04:00"))

    def test_pending(self):
        self.config["day_boundaries"].pop()
        obj = result(self.raw, self.config)
        for g in obj["gold_candidates"]:
            self.assertEqual((g["valid_from"], g["valid_to"]), (None, None))
        self.config["entity_map"] = []
        obj = result(self.raw, self.config)
        self.assertFalse(obj["gold_candidates"])
        self.assertEqual(len(obj["identity_map"]), 7)
        self.assertEqual([x["field"] for x in obj["pending_items"]].count("entity_id"), 2)

    def test_no_dst_basis(self):
        self.config["date_basis"] = "DST unknown"
        g = result(self.raw, self.config)["gold_candidates"][0]
        self.assertIsNone(g["valid_from"])

    def test_access(self):
        self.config.update(evidence_kind="actual", source_scope="public")
        obj = result(self.raw, self.config)
        a, b = obj["source_candidates"]
        self.assertEqual([a["available"], b["available"]], ["unknown", "no"])
        self.assertEqual(a["access_scope"], "restricted")
        self.assertEqual(obj["disclosure_scope"], "restricted")
        for i, source in enumerate((a, b), 1):
            self.assertEqual(source["evidence_id"], "CM.E." + digest(f"文{i}".encode()))
            self.assertEqual(source["origin_group"], "CM.O." + digest("组".encode()))
            for field in ("locator", "source_url", "retrieved_at", "raw_path", "raw_sha256"):
                self.assertIsNone(source[field])
                self.assertIn(field, source["uncertainty_reasons"])

    def test_d30(self):
        def number(token):
            raw = self.raw.replace(b"1.25", token)
            return json.loads(result(raw, self.config)["gold_candidates"][0]["qualifiers"],
                              parse_float=Decimal)["size"]
        for token in (b"1e-64", b"1e64", b"0." + b"3"*64):
            self.assertEqual(number(token), Decimal(token.decode()))
        for token in (b"1e-65", b"1e65", b"0." + b"3"*65, b"9007199254740992"):
            with self.assertRaises(Failure):
                number(token)

    def test_required_and_unique(self):
        for name in self.data:
            value = deepcopy(self.data)
            del value[name]
            with self.subTest(name=name), self.assertRaises(Failure):
                result(dump(value), self.config)
            if isinstance(self.data[name], list):
                value[name] = self.data[name] * 2
                with self.assertRaises(Failure):
                    result(dump(value), self.config)

    def test_references_types_scope(self):
        for name, changes in [
            ("claims", dict(required_parts=["value"])), ("claims", dict(value=None)),
            ("claims", dict(disclosable=1)), ("claims", dict(version=True)),
            ("claims", dict(next_review_at="2025-02-29")), ("evidence", dict(unexpected=False)),
            ("evidence", dict(valid_from="2024-03-11")), ("evidence", dict(available="false")),
            ("claim_evidence", dict(evidence_id="absent")), ("approved_sets", dict(version=2)),
            ("conflicts", dict(version=3)), ("publications", dict(version=3))]:
            value = deepcopy(self.data)
            value[name][0].update(changes)
            with self.subTest(name=name, changes=changes), self.assertRaises(Failure):
                result(dump(value), self.config)
        for value in (True, 2, 1.0):
            with self.assertRaises(Failure):
                result(dump(dict(self.data, schema_version=value)), self.config)

    def test_collisions(self):
        with patch("geo_eval.matrix.digest", return_value="0"*64), self.assertRaises(Failure):
            sidecar(
                self.raw, dump(dict(self.config, source_sha256="0"*64)))

    def test_invalid_mapping(self):
        for changes in [dict(source_sha256="0"*64), dict(source_matrix_version="1.0.0"),
                        dict(entity_map=self.config["entity_map"]*2),
                        dict(day_boundaries=self.config["day_boundaries"]*2),
                        dict(day_boundaries=[dict(day="2024-03-10", local_midnight=stamp)
                                             for stamp in ["2024-03-11T00:00:00Z"]])]:
            with self.assertRaises(Failure):
                sidecar(self.raw, dump(dict(self.config, **changes)))


class Exchanges(Local):
    invoke = test_cli.Commands.invoke

    def setUp(self):
        super().setUp()
        self.data, self.config = example()
        self.ws.write("cm", dump(self.data))
        self.ws.write("config", dump(self.config))
        self.args = self.ws, "cm", "config", "result"

    def test_cli(self):
        args = ("claim-matrix-import", "--input", "cm", "--mapping", "config", "--out", "result")
        for outcome in ("created", "no_op"):
            self.assertEqual(self.invoke(0, *args)["diagnostics"][0]["code"], outcome)
        self.assertEqual(self.invoke(0, "validate", "--bundle", "result")["status"], "diagnostic_only")
        self.invoke(2, "validate", "--bundle", "result", "--expected-plan-sha256", "0"*64)

    def test_tamper_and_replay(self):
        claim_matrix_import(*self.args)
        target = self.root/"result"
        files = {k: (target/k).read_bytes() for k in LAYOUT}
        self.assertEqual((target/"manifest.sha256").read_bytes(), manifest(files))
        files["sidecar.json"] += b" "
        (target/"sidecar.json").write_bytes(files["sidecar.json"])
        self.denied(4, validate, self.ws, "result")
        (target/"manifest.sha256").write_bytes(manifest(files))
        self.denied(4, validate, self.ws, "result")

    def test_target_conflict(self):
        claim_matrix_import(*self.args)
        before = inventory(self.root/"result")
        self.ws.write("config2", dump(dict(self.config, entity_map=[])))
        self.denied(3, claim_matrix_import, self.ws, "cm", "config2", "result")
        self.assertEqual(before, inventory(self.root/"result"))

    def test_lock_limits_paths(self):
        with locked(self.ws, "CM." + self.config["source_sha256"]):
            self.denied(5, claim_matrix_import, *self.args)
        self.denied(4, claim_matrix_import, self.ws, "../cm", "config", "result")
        with patch("geo_eval.storage.imports.BATCH_LIMIT", len(dump(self.data))):
            self.denied(5, claim_matrix_import, *self.args)
        with patch("geo_eval.storage.manifest.BATCH_LIMIT", 20):
            self.denied(5, claim_matrix_import, *self.args)
        self.assertFalse((self.root/"result").exists())

    def test_change_at_commit(self):
        original = self.ws.recheck

        def change(src):
            if src.name == "cm":
                (self.root/"cm").write_bytes(b"{}")
            original(src)
        with patch.object(self.ws, "recheck", change):
            self.denied(4, claim_matrix_import, *self.args)
        self.assertFalse((self.root/"result").exists())

    def test_interrupt_and_io(self):
        for err in (KeyboardInterrupt, OSError):
            with patch.object(self.ws, "commit", side_effect=err), self.assertRaises(err):
                claim_matrix_import(*self.args)
            self.assertFalse((self.root/"result").exists())
        self.assertEqual(claim_matrix_import(*self.args), "created")
