"""Exact-byte reuse, immutable boundaries and full replay rejection vectors."""

import json
import unittest
from decimal import Decimal
from fractions import Fraction
from unittest.mock import patch

from geo_eval import contract, exchange
from geo_eval.contract import loads, schema
from geo_eval.exchange import _ReplayChecks, _original, digest, document
from geo_eval.metrics.core import exact
from geo_eval.planner import encode
from geo_eval.report import compact
from geo_eval.scoring import verified_view
from geo_eval.storage.manifest import manifest
from geo_eval.validation.diagnostics import Failure
from test_m4_reports import frozen


class Proofs(unittest.TestCase):
    def setUp(self):
        self.proofs = _ReplayChecks()
        self.kind = "AnalysisConfig"
        self.config = dict(analysis_id="A", policy_sha256="a"*64)
        self.raw = encode(self.config)

    def read(self, raw, kind=None):
        return _original(kind or self.kind, raw, lambda _: True, self.proofs)

    def test_first_strict_then_exact_only(self):
        with patch.object(exchange, "loads", wraps=loads) as parse, \
                patch.object(exchange, "admit", wraps=exchange.admit) as check:
            self.read(self.raw)
            self.assertEqual(document(self.kind, dict(self.config), proofs=self.proofs), self.raw)
            self.assertEqual((parse.call_count, check.call_count), (1, 1))
            document(self.kind, self.config, proofs=_ReplayChecks())
            self.assertEqual((parse.call_count, check.call_count), (2, 2))

    def test_same_path_and_id(self):
        files = {"config.json": self.raw}
        self.read(files["config.json"])
        files["config.json"] = encode(dict(self.config, policy_sha256="b"*64))
        self.assertFalse(self.proofs.matches(self.kind, files["config.json"]))
        self.assertEqual(self.read(files["config.json"])["policy_sha256"], "b"*64)
        with self.assertRaises(Failure):
            document(self.kind, dict(self.config, extra=True), proofs=self.proofs)
        with self.assertRaises(Failure):
            document(self.kind, dict(self.config, policy_sha256="A"*64), proofs=self.proofs)

    def test_wrong_type(self):
        self.read(self.raw)
        self.assertFalse(self.proofs.matches("Span", self.raw))
        with self.assertRaises(Failure):
            document("Span", self.config, proofs=self.proofs)

    def test_rule_changes(self):
        self.read(self.raw)
        for key in ("_PRECISION", "_MAX_ORDER", "_MIN_ORDER", "_MAX_EXPONENT", "TEXT_LIMIT"):
            with self.subTest(key=key), patch.object(contract, key, 7):
                self.assertFalse(self.proofs.matches(self.kind, self.raw))
        with patch.dict(schema.CHECKER.checkers, {"uri": (lambda _: False, ValueError)}):
            self.assertFalse(self.proofs.matches(self.kind, self.raw))

    def test_schema_changes(self):
        self.read(self.raw)
        with patch.object(schema, "_read", return_value=b"{}"):
            with self.assertRaises(Failure) as err:
                document(self.kind, self.config, proofs=self.proofs)
            self.assertEqual(err.exception.code, "integrity_error")
        checker = schema.validator(self.kind)
        checker.schema["$defs"][self.kind]["required"].append("missing")
        with patch.object(exchange, "validator", return_value=checker):
            with self.assertRaises(Failure):
                document(self.kind, self.config, proofs=self.proofs)
        self.assertTrue(self.proofs.matches(self.kind, self.raw))

    def test_nested_mutation_and_format(self):
        kind = "TargetSourceSet"
        value = dict(set_id="A", exact_hosts=[], exact_urls=["https://host/x"],
                     match_policy="exact_host_or_url", redirect_policy="displayed_only",
                     uncertainty_reasons={})
        raw = encode(value)
        first = self.read(raw, kind)
        first["exact_urls"][0] = "https://host:99999"
        with self.assertRaises(Failure):
            document(kind, first, proofs=self.proofs)
        self.proofs.fresh(kind, raw)["exact_urls"].clear()
        self.assertEqual(self.proofs.fresh(kind, raw), value)

    def test_limits_and_spelling(self):
        self.read(b" " + self.raw)
        self.read(bytearray(self.raw))
        self.assertFalse(self.proofs.matches(self.kind, self.raw))
        self.proofs._remaining = len(self.raw)-1
        self.read(self.raw)
        self.assertFalse(self.proofs.matches(self.kind, self.raw))
        self.proofs = _ReplayChecks()
        for n in range(33):
            self.read(encode(dict(self.config, analysis_id=str(n))))
        self.assertEqual(len(self.proofs._proofs), 32)

    def test_numeric_spelling_and_duplicate(self):
        raw = encode(dict(start=0, end=10**127, quote="蓝🫐"))
        self.read(raw, "Span")
        self.assertTrue(self.proofs.matches("Span", raw))
        self.assertEqual(self.proofs.fresh("Span", raw), loads(raw))
        for value in [b"0e65", b"0.1e-64", b"1"*65, b'0,"start":0', b"NaN"]:
            changed = raw.replace(b'"start":0', b'"start":'+value)
            with self.subTest(value=value), self.assertRaises(Failure):
                self.read(changed, "Span")
            self.assertFalse(self.proofs.matches("Span", changed))

    def test_unicode_and_csv_tokens(self):
        for s in ("", "a", "砚", "a\nb", "\0\\\"/", "𐀀", "\u007f", "\u2028", "e\u0301"):
            for value in (s, [s, "A"], [s, s, s]):
                expected = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
                self.assertEqual(compact(value), expected)
                self.assertEqual(encode(value), expected.encode())
                self.assertEqual(loads(json.dumps(value, ensure_ascii=False).encode()), value)
        for bad in (b'"\xff"', b'"\xed\xa0\x80"', b'"\\uD800"', b'"a\tb"'):
            with self.assertRaises(Failure):
                loads(bad)

    def test_integer_closure(self):
        for n in (0, -1, 10**64-1, 10**64, 10**127, 10**127+1, 10**128):
            for value in (n, Fraction(n), Decimal(n)):
                codes = []
                expected = n if n <= 10**127 else None
                self.assertEqual(exact(value, codes), expected)
                self.assertEqual(codes, [] if expected is not None else ["outside_d30"])


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = frozen()
        cls.plan = digest(cls.files["plan.json"])
        cls.control = manifest(cls.files)

    def test_live_replay(self):
        hits = []
        original = _ReplayChecks.matches

        def trace(proofs, kind, raw):
            ok = original(proofs, kind, raw)
            if ok:
                hits.append(raw)
            return ok

        with patch.object(_ReplayChecks, "matches", trace):
            verified_view(self.files, self.plan, digest(self.control))
        self.assertIn(self.files["dataset.json"], hits)
        self.assertEqual(manifest(self.files), self.control)

    def test_decimal_projection(self):
        value = loads(self.files["dataset.json"])
        number = Decimal("0." + "0"*63 + "1"*64)
        value["claim_instances"][0]["value"] = number
        raw = encode(value)
        proofs = _ReplayChecks()
        original = _original("Dataset", raw, lambda _: True, proofs)
        self.assertTrue(proofs.matches("Dataset", raw))
        clone = proofs.fresh("Dataset", raw)
        actual = clone["claim_instances"][0]["value"]
        self.assertIs(type(actual), Decimal)
        self.assertEqual(actual.as_tuple(), number.as_tuple())
        self.assertEqual(original, clone)
        self.assertEqual(encode(clone), raw)

    def test_no_proofs_equivalent(self):
        args = self.files, self.plan, digest(self.control)
        expected = verified_view(*args)
        with patch.object(_ReplayChecks, "matches", return_value=False):
            self.assertEqual(verified_view(*args), expected)

    def test_rehashed_tampering(self):
        for suffix in (".parent.json", ".patch.json", ".txt"):
            name = next(k for k in self.files if k.endswith(suffix)
                        and (suffix != ".txt" or k.startswith("raw/")))
            bad = dict(self.files)
            bad[name] += b" "
            with self.subTest(name=name), self.assertRaises(Failure) as err:
                verified_view(bad, self.plan, digest(manifest(bad)))
            self.assertIn(err.exception.exit_code, (3, 4))
        self.assertEqual(manifest(self.files), self.control)
