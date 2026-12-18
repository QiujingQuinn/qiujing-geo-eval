import json
import subprocess
import sys
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from referencing.exceptions import Unresolvable
from test_entry import child_import

from geo_eval.contract import schema
from geo_eval.validation import check
from geo_eval.validation.diagnostics import Failure, report

PIN = "c86d046eefbc47b71c9a1121550d5129d87c1b7b41d1c2e2094a5b9c98e17123"
SPAN = b'{"start":0,"end":1,"quote":"x"}'
METRIC = b'''{
    "metric_id":"x","group_id":"y","status":"measured","unit":"ratio","value":0.5,
    "numerator":1,"denominator":2,"eligible_count":2,"known_count":2,"unknown_count":0,
    "unknown_applicability_count":0,"lower_bound":0,"upper_bound":1,"conditional_value":null,
    "interval":{"method":"wilson","confidence":0.95,"lower":0.1,"upper":0.9},
    "reason_codes":[],"details_ref":"synthetic"
}'''


class Contract(unittest.TestCase):
    def test_frozen(self):
        data = Path(schema.__file__).with_name("geo-eval-contract.schema.json").read_bytes()
        self.assertEqual(sha256(data).hexdigest(), PIN)
        doc = json.loads(data)
        self.assertEqual(doc["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(doc["$id"], "urn:quinn:geo-eval:design:d0.2")
        self.assertEqual(doc["$ref"], "#/$defs/Dataset")
        self.assertEqual(len(doc["$defs"]), 42)
        for name, key in [("Plan", "schema_version"), ("DiagnosticReport", "contract_version")]:
            self.assertEqual(doc["$defs"][name]["properties"][key]["const"], "2.0.0")
        formats = Counter()

        def visit(node):
            if isinstance(node, dict):
                if "$ref" in node:
                    self.assertIn(node["$ref"], {"#/$defs/"+k for k in doc["$defs"]})
                if "format" in node:
                    formats[node["format"]] += 1
                for value in node.values():
                    visit(value)
            elif isinstance(node, list):
                for value in node:
                    visit(value)

        visit(doc)
        self.assertEqual(formats, {"date": 1, "date-time": 25, "uri": 5})

    def test_offline(self):
        # Run the audit in a fresh interpreter so its hook cannot affect other tests.
        test = """
import sys
events = []
def audit(event, args):
    if event.startswith("socket."):
        events.append(event)
        raise AssertionError(event)

sys.addaudithook(audit)
""" + child_import() + """
from geo_eval.validation import check
from geo_eval.contract import schema
from geo_eval.validation.diagnostics import Failure
doc = schema._load()
doc["$defs"]["Span"] = {"$ref":"https://example.invalid/other"}
try:
    schema._verify(doc)
except Failure as error:
    assert error.exit_code == 4
else:
    raise AssertionError("accepted remote reference")
data = b'{"set_id":"s","exact_hosts":[],"exact_urls":["https://example.invalid"],"match_policy":"exact_host_or_url","redirect_policy":"displayed_only","uncertainty_reasons":{}}'
assert check(data, 'TargetSourceSet').exit_code == 0
assert check(b'{"$ref":"https://example.invalid"}').exit_code == 3
v = schema.validator('TargetSourceSet')
v.schema['$defs']['TargetSourceSet'] = {'$ref':'https://example.invalid/never'}
assert check(data, 'TargetSourceSet').exit_code == 0
assert not events
"""
        result = subprocess.run([sys.executable, "-IB", "-c", test],
                                cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(result.returncode, 0)

    def test_guard(self):
        doc = json.loads(Path(schema.__file__).with_name("geo-eval-contract.schema.json").read_bytes())
        for value in [{"$ref":"https://example.invalid"}, {"$ref":"file:///x"},
                      {"$ref":"#/$defs/missing"}, {"$dynamicRef":"//example.invalid"},
                      {"format":"new"}]:
            with self.assertRaises(Failure) as caught:
                schema._verify({**doc, "$defs": {**doc["$defs"], "Span": value}})
            self.assertEqual(caught.exception.exit_code, 4)
        for key in ["$schema", "$id", "$ref", "title"]:
            with self.assertRaises(Failure):
                schema._verify({**doc, key:"wrong"})
        doc["$defs"]["Plan"]["properties"]["schema_version"]["const"] = "3.0.0"
        with self.assertRaises(Failure):
            schema._verify(doc)

    def test_integrity_and_io(self):
        for change, code in [({"return_value":b"{}"}, 4), ({"side_effect":OSError("HIDDEN")}, 5)]:
            with patch.object(schema, "_read", **change):
                with self.assertRaises(Failure) as caught:
                    schema._load()
                self.assertEqual(caught.exception.exit_code, code)
                self.assertNotIn("HIDDEN", str(caught.exception))

    def test_structure(self):
        self.assertEqual(check(SPAN, "Span").exit_code, 0)
        self.assertEqual(check(SPAN).exit_code, 3)
        self.assertEqual(check(b"{}", "https://example.invalid").exit_code, 2)
        self.assertEqual(check(b'{"start":0,"end":1}', "Span").exit_code, 3)
        self.assertEqual(check(SPAN[:-1]+b',"extra":0}', "Span").exit_code, 3)

    def test_local_ref_and_version(self):
        envelope = check(SPAN, "Span").as_dict()
        self.assertEqual(envelope, dict(contract_version="2.0.0", operation="validate",
                                        status="ok", anchor_status="not_checked",
                                        exit_code=0, diagnostics=[]))
        envelope["diagnostics"] = [dict(code="example", severity="info", object_type="Span",
                                        object_id=None, field=None, input_location=None, message="ok")]
        for severity, status in [("info", 0), ("fatal", 3)]:
            envelope["diagnostics"][0]["severity"] = severity
            result = check(json.dumps(envelope).encode(), "DiagnosticReport")
            self.assertEqual(result.exit_code, status)
        issue = result.diagnostics[0]
        self.assertEqual((issue.field, issue.input_location), ("diagnostics.severity", "input[0]"))
        self.assertIn("enum", issue.message)

    def test_private_keys_and_values(self):
        raw = b'{"start":"https://HIDDEN:TOKEN@test","end":1,"quote":"HIDDEN","TOKEN":5}'
        body = json.dumps(check(raw, "Span").as_dict())
        self.assertNotIn("HIDDEN", body)
        self.assertNotIn("TOKEN", body)
        self.assertNotIn("HIDDEN", json.dumps(check(b"{}", "HIDDEN").as_dict()))

    def test_fail_before_validation(self):
        with patch.object(schema, "validator", side_effect=AssertionError):
            self.assertEqual(check(b'{"secret":', "Span").exit_code, 2)
            self.assertEqual(check(b'['*65).exit_code, 5)

    def test_required_field(self):
        issue = check(b'{"start":0,"end":1}', "Span").diagnostics[0]
        self.assertEqual(issue.field, "quote")
        self.assertIn("required", issue.message)

    def test_id_boundaries(self):
        data = dict(exact_hosts=[], exact_urls=["https://host/x"], set_id="S1",
                    match_policy="exact_host_or_url", redirect_policy="displayed_only",
                    uncertainty_reasons={})
        for name in ["S1", "A"*128, "9.z_-"]:
            for suffix, code in [("", 0), ("\n", 3), ("\r\n", 3), ("\r", 3)]:
                with self.subTest(name=name, suffix=suffix):
                    data["set_id"] = name + suffix
                    self.assertEqual(check(json.dumps(data).encode(), "TargetSourceSet").exit_code, code)
        for name in ["", "A"*129, "_X", "中"]:
            data["set_id"] = name
            self.assertEqual(check(json.dumps(data).encode(), "TargetSourceSet").exit_code, 3)
        self.assertEqual(check(SPAN.replace(b'"x"', br'"x\n"'), "Span").exit_code, 0)

    def test_pinned_pattern_inventory(self):
        examples = {
            r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$": ("S1", 117),
            r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$": ("0.12.3", 35),
            r"^[a-f0-9]{64}$": ("a"*64, 19),
            r"^(0|[1-9][0-9]*)(\.[0-9]*[1-9])?$": ("0.01", 4),
            r"^inbox/[A-Za-z0-9_-]+\.txt$": ("inbox/A.txt", 2),
            r"^raw/[A-Za-z0-9_-]+\.txt$": ("raw/A.txt", 5),
            r"^provenance/[A-Za-z0-9_.-]+$": ("provenance/A.json", 12),
            r"^\d{4}-\d{2}-\d{2}$": ("2000-02-29", 1),
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$":
                ("2000-02-29T00:00:00Z", 25),
            r"^https?://": ("https://host/a", 5),
        }
        counts = Counter()
        validator = schema.validator("Dataset")

        def visit(node):
            if isinstance(node, list):
                for child in node:
                    visit(child)
            elif isinstance(node, dict):
                if "pattern" in node:
                    pattern = node["pattern"]
                    counts[pattern] += 1
                    sample = examples[pattern][0]
                    field = validator.evolve(schema=node)
                    self.assertTrue(field.is_valid(sample), pattern)
                    if pattern.endswith("$"):
                        for tail in ["\n", "\r\n"]:
                            self.assertFalse(field.is_valid(sample+tail), pattern)
                for child in node.values():
                    visit(child)
        visit(validator.schema)
        self.assertEqual(counts, {k:v[1] for k,v in examples.items()})

    def test_validator_isolation(self):
        bad = dict(set_id="bad!", exact_hosts=[], exact_urls=["https://host/x"],
                   match_policy="exact_host_or_url", redirect_policy="displayed_only",
                   uncertainty_reasons={})
        kind = "TargetSourceSet"
        before = schema.validator(kind)
        self.assertFalse(before.is_valid(bad))
        del before.schema["$defs"][kind]["properties"]["set_id"]["pattern"]
        self.assertTrue(before.is_valid(bad))
        after = schema.validator(kind)
        self.assertFalse(after.is_valid(bad))
        self.assertEqual(check(json.dumps(bad).encode(), kind).exit_code, 3)
        self.assertEqual(after.schema["$defs"], schema._load()["$defs"])
        self.assertEqual(sha256(schema._read()).hexdigest(), PIN)

    def test_checker_isolation(self):
        a = schema.validator("Span")
        a.format_checker.checkers.clear()
        b = schema.validator("Span")
        self.assertEqual(set(b.format_checker.checkers), {"date", "date-time", "uri"})
        self.assertFalse(b.format_checker.conforms("https://host:99999", "uri"))

    def test_trusted_boundary(self):
        for effect, expected in [(Unresolvable(ref="HIDDEN"), 4),
                                 (Failure("io_error"), 5), (Failure("integrity_error"), 4)]:
            with patch.object(schema, "validator") as make:
                make.return_value.iter_errors.side_effect = effect
                result = check(SPAN, "Span")
                self.assertEqual(result.exit_code, expected)
                self.assertNotIn("HIDDEN", json.dumps(result.as_dict()))

    def test_resource_rejection_at_entry(self):
        for failure, code in [({"return_value": b"{}"}, 4),
                              ({"side_effect": OSError("HIDDEN")}, 5)]:
            schema._contract.cache_clear()
            with patch.object(schema, "_read", **failure):
                result = check(SPAN, "Span")
                self.assertEqual(result.exit_code, code)
                self.assertNotIn("HIDDEN", json.dumps(result.as_dict()))
            self.assertEqual(check(SPAN, "Span").exit_code, 0)

    def test_integer(self):
        for value, expected in [(b"1.0", 0), (b"1e0", 0), (b"true", 3),
                                (b'"1"', 3), (b"1.1", 3), (b"-1", 3)]:
            self.assertEqual(check(SPAN.replace(b":0", b":"+value), "Span").exit_code, expected)

    def test_exact_constraints(self):
        self.assertEqual(check(METRIC, "MetricResult").exit_code, 0)
        for key, replacement in [(b"0.95", b"0.95000000000000000001"),
                                 (b"0.9}", b"1.00000000000000000001}"), (b"0.1", b"true")]:
            self.assertEqual(check(METRIC.replace(key, replacement), "MetricResult").exit_code, 3)

    def test_diagnostics(self):
        for raw, expected in [(b'{"HIDDEN":', 2), (b'{"HIDDEN":"C:\\\\private"}', 3)]:
            result = check(raw, "Span")
            self.assertEqual(result.exit_code, expected)
            data = result.as_dict()
            self.assertEqual((data["status"], data["anchor_status"]), ("error", "not_checked"))
            body = json.dumps(data)
            for token in ["HIDDEN", "private"]:
                self.assertNotIn(token, body)
            self.assertEqual(check(body.encode(), "DiagnosticReport").exit_code, 0)
            self.assertEqual(check(body.replace("2.0.0", "1.0.0").encode(), "DiagnosticReport").exit_code, 3)
        issue = check(SPAN.replace(b":0", b":false"), "Span").diagnostics[0]
        self.assertEqual((issue.field, issue.object_type, issue.code), ("start", "Span", "invalid_schema"))

    def test_priority(self):
        codes = ["parse_error", "invalid_schema", "io_error", "integrity_error"]
        for count, expected in enumerate([2, 3, 5, 4], 1):
            self.assertEqual(report(Failure(c) for c in codes[:count]).exit_code, expected)

    def test_diagnostic_limit(self):
        for n, expected in [(1000, 3), (1001, 5)]:
            data = json.dumps(dict(contract_version="2.0.0", operation="validate", status="ok",
                                   exit_code=0, anchor_status="not_checked", diagnostics=[None]*n))
            result = check(data.encode(), "DiagnosticReport")
            self.assertEqual((len(result.diagnostics), result.exit_code), (1000, expected))
            last = result.diagnostics[-1]
            if n > 1000:
                self.assertEqual((last.severity, last.code), ("warning", "resource_limit"))
                self.assertIn("1001", last.message)
