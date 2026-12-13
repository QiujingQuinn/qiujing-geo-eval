"""Report serialization, deterministic equality, transaction and CLI boundaries."""

import csv
import io
import json
import unittest
from decimal import Decimal
from unittest.mock import patch

import test_annotation as ink
import test_cli
from geo_eval.analysis import LAYOUT, ENV, execute, compare_payloads, metadata
from geo_eval.annotation import advance
from geo_eval.contract import FILE_LIMIT, loads
from geo_eval.exchange import digest, checked
from geo_eval.metrics.groups import calculate
from geo_eval.planner import encode
from geo_eval.report import DETAIL, ISSUE, PAYLOADS, safe, payloads, table
from geo_eval.scoring import verified_view
from geo_eval.storage.manifest import manifest
from geo_eval.validation.diagnostics import Failure
from test_storage import Local, inventory


def frozen():
    parent = ink.parent()
    return advance(ink.apply(parent, ink.view(parent)), "2.0.0")


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files = frozen()
        cls.h = digest(manifest(files))
        _, cls.view = verified_view(files, digest(files["plan.json"]), cls.h)
        cls.output = payloads(cls.view, "A", cls.h, *calculate(cls.view))

    def test_six(self):
        self.assertEqual(set(self.output), set(PAYLOADS))
        self.assertEqual(payloads(self.view, "A", self.h, *calculate(self.view)), self.output)
        for b in self.output.values():
            self.assertTrue(b.endswith(b"\n"))
            self.assertNotIn(b"\r", b)
            self.assertFalse(b.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(ink.BODY.encode(), b)

    def test_sort_and_roundtrip(self):
        for filename, keys in (("metrics.json", ("group_id", "metric_id")),
                               ("groups.json", ("group_id",)), ("gates.json", ("group_id",))):
            raw = self.output[filename]
            rows = loads(raw)
            self.assertEqual(encode(rows)+b"\n", raw)
            seq = [tuple(r[k] for k in keys) for r in rows]
            self.assertEqual(seq, sorted(set(seq)))

    def test_metadata(self):
        obj = metadata(self.view, "A", self.h, self.output)
        checked("Analysis", obj)
        self.assertEqual({x["path"]: x["sha256"] for x in obj["outputs"]},
                         {k: digest(v) for k, v in self.output.items()})
        self.assertEqual(obj["environment_ref"], ENV)
        self.assertEqual(len(LAYOUT), 8)

    def test_empty_table(self):
        for fields in (ISSUE, DETAIL):
            self.assertEqual(table(fields, []), (",".join(fields)+"\n").encode())

    def test_formula_and_unicode(self):
        for prefix in "=+-@\t":
            text = prefix + '纸"🫐,\r\n'
            row = dict(group_id=None, metric_id=None, code="unknown", severity="info",
                       object_type=text, object_id="A", message=text)
            raw = table(ISSUE, [row, row, dict(row, object_id="B")])
            parsed = list(csv.DictReader(io.StringIO(raw.decode("ascii"))))
            self.assertEqual(len(parsed), 2)
            self.assertEqual([x["object_id"] for x in parsed], ["A", "B"])
            for k in ("message", "object_type"):
                self.assertTrue(parsed[0][k].startswith('"'))
                self.assertEqual(json.loads(parsed[0][k]), text)
            with self.assertRaises(Failure):
                table(ISSUE, [dict(row, object_id=text)])

    def test_decimal_csv(self):
        row = dict(group_id="G", metric_id="M", unit_type="run", unit_ids=["X"],
                   role="included", label="=1", numerator=0, denominator=Decimal("1e-64"),
                   weight=10**127, value=None, reason_codes=[])
        raw = table(DETAIL, [row])
        result = list(csv.DictReader(io.StringIO(raw.decode())))[0]
        self.assertEqual(result["weight"], "1"+"0"*127)
        self.assertEqual(result["denominator"], "0."+"0"*63+"1")
        self.assertEqual(result["numerator"], "0")
        self.assertEqual(result["value"], "")

    def test_markdown(self):
        text = safe("![click](https://example.invalid)<script>*|#")
        for c in "[<*(|:":
            self.assertNotIn(c, text)
        self.assertNotIn(b"https://", self.output["report.md"])

    def test_legal_difference(self):
        old = dict(self.output)
        old["report.md"] += b"\n"
        with self.assertRaises(Failure) as ctx:
            compare_payloads(old, self.output)
        self.assertEqual(ctx.exception.exit_code, 6)

    def test_bad_graph(self):
        for key in PAYLOADS[:5]:
            with self.assertRaises(Failure) as ctx:
                compare_payloads({**self.output, key: b"[]\n"}, self.output)
            self.assertEqual(ctx.exception.exit_code, 3)

    def test_config_closed(self):
        base = dict(analysis_id="X", policy_sha256="0"*64)
        for key in ("weight", "retry_policy", "independence", "filter", "thresholds", "group_keys"):
            with self.assertRaises(Failure):
                checked("AnalysisConfig", {**base, key: 1})

    def test_output_limits(self):
        with patch("geo_eval.report.FILE_LIMIT", 100):
            with self.assertRaises(Failure) as ctx:
                payloads(self.view, "A", self.h, *calculate(self.view))
            self.assertEqual(ctx.exception.exit_code, 5)
        chunk = b"x"*FILE_LIMIT
        self.assertTrue(manifest({"details.csv": chunk}))
        for files in ({"details.csv": chunk+b"x"}, {str(i): chunk for i in range(4)}):
            with self.assertRaises(Failure) as ctx:
                manifest(files)
            self.assertEqual(ctx.exception.exit_code, 5)


class Transactions(Local):
    def setUp(self):
        super().setUp()
        files = frozen()
        self.anchor = digest(files["plan.json"])
        for k, v in {**files, "manifest.sha256": manifest(files)}.items():
            self.ws.write("bundle/"+k, v)
        policy = loads(files["plan.json"])["analysis_policy"]
        self.ws.write("config", encode(dict(analysis_id="Trial", policy_sha256=digest(encode(policy)))))

    def evaluate(self, out="output"):
        return execute(self.ws, "bundle", out, self.anchor, config="config")

    def test_entry_points(self):
        invoke = test_cli.Commands.invoke
        for op, flag, name, target in (("evaluate", "--config", "config", "A"),
                                       ("reproduce", "--analysis", "A", "B")):
            result = invoke(self, 0, op, "--bundle", "bundle", flag, name,
                            "--out", target, "--expected-plan-sha256", self.anchor)
            self.assertEqual(result["anchor_status"], "matched")
            self.assertEqual(len((self.root/target/"manifest.sha256").read_text().splitlines()), 8)
        for name in PAYLOADS:
            self.assertEqual((self.root/"A"/name).read_bytes(), (self.root/"B"/name).read_bytes())

    def test_noop_full_inventory(self):
        self.assertEqual(self.evaluate()[1], "created")
        before = inventory(self.root/"output")
        self.assertEqual(self.evaluate()[1], "no_op")
        self.assertEqual(inventory(self.root/"output"), before)
        self.ws.write("output/unlisted", b"")
        self.denied(4, self.evaluate)

    def test_existing_other_request(self):
        self.evaluate()
        before = inventory(self.root/"output")
        cfg = self.root/"config"
        cfg.write_bytes(encode(dict(loads(cfg.read_bytes()), analysis_id="Other")))
        self.assertEqual(self.denied(3, self.evaluate), "conflict")
        self.assertEqual(inventory(self.root/"output"), before)

    def test_interruption(self):
        with patch.object(self.ws, "commit", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.evaluate()
        self.assertFalse((self.root/"output").exists())
        self.assertTrue(list((self.root/"staging").iterdir()))

    def test_manifest_case_mismatch(self):
        control = self.root/"bundle/manifest.sha256"
        raw = control.read_bytes()
        control.write_bytes(raw.replace(b"  plan.json", b"  plaN.json"))
        self.assertEqual(self.denied(4, self.evaluate), "integrity_error")
        self.assertFalse((self.root/"output").exists())

    def test_paths(self):
        for path in ("../other", "locks/out", "staging/out", "output:stream", "bundle/inside"):
            self.denied(4, self.evaluate, path)
