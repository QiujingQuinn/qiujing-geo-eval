from copy import deepcopy
from hashlib import sha256
import json
import unittest

from geo_eval.contract import loads
from geo_eval.planner import prepare, compare, encode
from geo_eval.validation.diagnostics import Failure
from test_fixture import fixture, compact, queries_csv


class Plans(unittest.TestCase):
    def setUp(self):
        self.p = fixture()

    def reject(self, data, status=3, csv=None):
        with self.assertRaises(Failure) as ctx:
            prepare(data, csv)
        self.assertEqual(ctx.exception.exit_code, status)

    def test_original(self):
        raw = json.dumps(self.p, ensure_ascii=False, indent=2).encode()
        result = prepare(raw)
        expected = compact(self.p)
        self.assertEqual(result.data, expected)
        self.assertEqual(result.digest, sha256(expected).hexdigest())
        self.assertEqual(result.originals, {"spec.json": raw})
        self.assertNotEqual(result.digest, sha256(raw).hexdigest())
        self.assertEqual(prepare(result.data).data, result.data)
        self.assertIn(b'\\ud83e\\uded0', expected)

    def test_order(self):
        def flip(v):
            if isinstance(v, dict):
                return {k: flip(x) for k, x in reversed(v.items())}
            if isinstance(v, list) and v != self.p["analysis_policy"]["group_keys"]:
                return [flip(x) for x in reversed(v)]
            return v
        self.assertEqual(prepare(compact(flip(self.p))).data, compact(self.p))
        self.p["analysis_policy"]["group_keys"].reverse()
        self.assertEqual(encode(self.p), compact(self.p))
        self.reject(compact(self.p))

    def test_changes(self):
        for group, key, value in [
                ("queries", "query_text", "蓝"), ("gold_snapshots", "value", False),
                ("conditions", "region", "other"), ("slots", "replicate_id", 3),
                ("demand_rules", "weight", "3"),
                ("conditions", "window_start", "2026-02-01T08:00:00+08:00")]:
            p = deepcopy(self.p)
            p[group][0][key] = value
            self.assertNotEqual(prepare(compact(p)).digest, sha256(compact(self.p)).hexdigest())

    def test_unique(self):
        for key, rows in self.p.items():
            if isinstance(rows, list):
                with self.subTest(key=key):
                    self.reject(compact(dict(self.p, **{key: rows + rows[:1]})))
        self.p["slots"][0]["replicate_id"] = 2
        self.reject(compact(self.p))

    def test_threshold_and_sets(self):
        for rows in [self.p["risk_rules"][0]["thresholds"], self.p["entities"][0]["aliases"],
                     self.p["slots"][0]["gold_snapshot_ids"]]:
            rows.append(rows[0])
            self.reject(compact(self.p))
            rows.pop()

    def test_references(self):
        for section, key, value in [
                ("queries", "target_entity_version", "0.0.1"),
                ("slots", "condition_id", "X"), ("slots", "query_version", "0.0.1"),
                ("slots", "gold_snapshot_ids", ["G3"]), ("slots", "risk_rule_id", "No"),
                ("slots", "target_source_set_id", "No"), ("slots", "expected_facts_state", "no"),
                ("slots", "gold_snapshot_ids", []), ("gold_snapshots", "entity_id", "X"),
                ("gold_snapshots", "market", "Elsewhere"), ("gold_snapshots", "valid_from", None),
                ("risk_rules", "critical_claim_ids", ["Z"]), ("risk_rules", "applicable_metrics", []),
                ("demand_rules", "weight", "0"), ("demand_rules", "core_query_id", "Z"),
                ("conditions", "interface", "api"), ("target_source_sets", "exact_hosts", ["X:80"])]:
            p = deepcopy(self.p)
            p[section][0][key] = value
            with self.subTest(section=section, key=key):
                self.reject(compact(p))

    def test_weights(self):
        for x in ["0.50", "1.01", "1e-2"]:
            self.p["analysis_policy"]["appearance_weights"]["passing"] = x
            self.reject(compact(self.p))
        self.p["analysis_policy"]["appearance_weights"].update(passing="0.4", substantive="0.2")
        self.reject(compact(self.p))

    def test_reasons(self):
        policy = self.p["analysis_policy"]
        policy["waiting_limit_seconds"] = None
        self.reject(compact(self.p))
        why = dict(kind="unknown", reason="Undecided.")
        self.p["uncertainty_reasons"]["analysis_policy.waiting_limit_seconds"] = why
        slot = self.p["slots"][0]
        slot.update(expected_facts_state="unknown", gold_snapshot_ids=[])
        self.reject(compact(self.p))
        slot["uncertainty_reasons"]["expected_facts_state"] = why
        prepare(compact(self.p))
        slot["uncertainty_reasons"]["unlisted"] = why
        self.reject(compact(self.p))

    def test_window(self):
        self.reject(compact(dict(self.p, window_end=self.p["window_start"])))
        g = self.p["gold_snapshots"][0]
        g.update(valid_from="2026-01-01T00:00:00Z", valid_to="2026-02-01T01:00:00+01:00")
        self.reject(compact(self.p))
        g["valid_to"] = None
        why = dict(kind="unknown", reason="Not checked.")
        g["uncertainty_reasons"]["valid_to"] = why
        self.reject(compact(self.p))
        why.update(kind="not_applicable", reason="No known expiry.")
        prepare(compact(self.p))

    def test_csv(self):
        csv = queries_csv(self.p["queries"][0])
        self.reject(compact(self.p), csv=csv)
        spec = compact(dict(self.p, queries=[]))
        result = prepare(spec, csv)
        self.assertEqual(result.data, compact(self.p))
        self.assertEqual(result.originals["queries.csv"], csv)
        for bad in (csv.replace(b"intent", b"market"), csv+b"\r\n", csv+b'"broken',
                    csv.replace(b"Color", b'Co"lor'), csv[:-2]+b",", csv.replace(b"{}", b""),
                    b"\xff", b""):
            self.reject(spec, 2, bad)

    def test_slots_limit(self):
        self.p["slots"] = [dict(self.p["slots"][0], slot_id=f"x{i}", replicate_id=i)
                           for i in range(1, 10001)]
        self.assertEqual(len(loads(prepare(compact(self.p)).data)["slots"]), 10000)
        self.p["slots"].append(dict(self.p["slots"][0], slot_id="extra", replicate_id=10001))
        self.reject(compact(self.p), 5)

    def test_expansion_limit(self):
        self.p["entities"][0]["aliases"] = [str(i)+"🫐"*260000 for i in range(11)]
        raw = json.dumps(self.p, ensure_ascii=False).encode()
        self.assertLess(len(raw), 32*1024**2)
        self.reject(raw, 5)

    def test_partial_and_unresolved(self):
        slot = self.p["slots"][0]
        slot.update(expected_facts_state="unknown")
        slot["uncertainty_reasons"]["expected_facts_state"] = {
            "kind": "pending", "reason": "Additional swatches may be needed."}
        self.assertEqual(prepare(compact(self.p)).data, compact(self.p))
        self.p["conditions"].append(dict(self.p["conditions"][0], condition_id="Other",
                                        window_start="2026-02-02T08:00:00+08:00"))
        self.reject(compact(self.p))

    def test_exact(self):
        base = compact(self.p)
        for literal, expected in [(b"1e64", b"1"+b"0"*64), (b"1e-64", b"0."+b"0"*63+b"1"),
                                  (b"-0.00", b"0"), (b"1.000", b"1"), (b"true", b"true"),
                                  (b'"1"', b'"1"'), (b"9"*64+b"e64", b"9"*64+b"0"*64)]:
            result = prepare(base.replace(b"701", literal))
            self.assertEqual(result.data, base.replace(b"701", expected))
            self.assertEqual(prepare(result.data).digest, result.digest)
        self.reject(base.replace(b"701", b"0.1e-64"))

    def test_anchor(self):
        result = prepare(compact(self.p))
        self.assertEqual(compare(result, None), "unanchored")
        self.assertEqual(compare(result, result.digest, {"plan": self.p}), "matched")
        self.p["slots"].pop()
        with self.assertRaises(Failure) as ctx:
            compare(result, result.digest, {"plan": self.p})
        self.assertEqual(ctx.exception.exit_code, 4)
