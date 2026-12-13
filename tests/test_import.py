"""Independent expectations for synthetic swatches, with no platform data."""

import csv
from hashlib import sha256
import io
import json
import unittest
from unittest.mock import patch

from geo_eval.adapters import Readers, _convert
from geo_eval.contract import loads
from geo_eval.drafts import Draft
from geo_eval.operations import import_runs, validate
from geo_eval.storage import locked
from geo_eval.storage.imports import Batch
from geo_eval.validation.diagnostics import Failure
from test_fixture import compact, fixture
from test_storage import Local, inventory, digest
import test_cli


TEXT = '砚🫐, "e\u0301"\r\n第二行\n'
START = "2026-02-01T08:00:00+08:00"
END = "2026-02-02T00:00:00Z"
ANSWERS = ("success", "zero_result", "refusal")
STATES = (*ANSWERS, "timeout", "error", "inaccessible", "not_run")


def explained(**row):
    return dict(row, uncertainty_reasons={
        k: dict(kind="not_applicable", reason="Absent by design.")
        for k, value in row.items() if value is None})


def citation(i=1, **changes):
    fields = dict(citation_id=f"C{i}", run_id=f"R{i}", displayed_url="https://ink.invalid/1",
                  displayed_locator="页 2", final_url=None, evidence_id=None, evidence_version=None,
                  position=1, display_status="displayed")
    fields.update(changes)
    return explained(**fields)


def observation(state="success", i=1, n=1, cites=(), **changes):
    active = state != "not_run"
    fields = dict(slot_id=f"Tile{i}", run_id=f"R{i}", attempt_id=f"A.{i}.{n}" if active else None,
                  attempt_no=n if active else None, status=state, timestamp=START if active else None,
                  raw_text=TEXT if state in ANSWERS else None, raw_input_path=None,
                  failure_reason=None if state == "success" else "Recorded: " + state,
                  retry_reason="Repeat for record" if n > 1 else None,
                  observed_condition_note="Ink test", citation_observable="yes" if state in ANSWERS else "no",
                  capture_complete="yes" if state in ANSWERS else "no",
                  configuration_deviation=None)
    fields.update(changes)
    return dict(explained(**fields), citations=list(cites))


def csv_bytes(row):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    keys = [k for k in row if k != "citations"]
    writer.writerow(keys)
    writer.writerow([json.dumps(row[k]) if isinstance(row[k], dict) else row[k] for k in keys])
    return buf.getvalue().encode("utf-8-sig")


def lines(*rows):
    return b"\n".join(json.dumps(row, ensure_ascii=False).encode() for row in rows)


def draft(*rows):
    result = Draft(compact(fixture()))
    result.append("1.0.0", "jsonl", lines(*rows), None, None)
    return loads(result.payload()["dataset.json"])


class Observations(unittest.TestCase):
    def reject(self, code, fn, *args):
        with self.assertRaises(Failure) as ctx:
            fn(*args)
        self.assertEqual(ctx.exception.exit_code, code)

    def test_seven_states(self):
        for status in STATES:
            with self.subTest(status=status):
                row = observation(status)
                data = draft(row)
                run, = data["runs"]
                self.assertEqual(run["run_status"], status)
                self.assertEqual(run["selected_attempt_id"], row["attempt_id"])
                self.assertEqual(len(data["attempts"]), int(status != "not_run"))
                for key in ("timestamp", "capture_complete", "citation_observable",
                            "configuration_deviation", "failure_reason"):
                    self.assertEqual(run[key], row[key])
                self.assertEqual(data["bundle_state"], "draft")
                self.assertEqual(data["run_annotations"], [])
                self.assertIn(("Tile2", "run"), [(p["object_id"], p["field"]) for p in data["pending_items"]])

    def test_first_timeout_retry_success(self):
        first = observation("timeout", configuration_deviation="delay")
        second = observation(n=2, timestamp=END)
        data = draft(second, first)
        self.assertEqual(data["runs"], draft(first)["runs"])
        run, = data["runs"]
        self.assertEqual((run["run_status"], run["raw_path"], run["configuration_deviation"]),
                         ("timeout", None, "delay"))
        self.assertEqual([a["attempt_no"] for a in data["attempts"]], [1, 2])
        self.assertEqual(data["attempts"][1]["raw_sha256"], digest(TEXT.encode()))

    def test_sequence_and_identity(self):
        one = observation()
        for rows in [(one, one), (one, observation(attempt_id="B")), (one, observation(n=3)),
                     (one, observation(n=2, run_id="B")), (one, observation(i=2, run_id="R1")),
                     (one, observation(i=2, attempt_id="A.1.1")), (one, observation("not_run")),
                     (one, observation(n=2, timestamp="2026-01-31T23:59:59Z")),
                     (observation(n=2),), (observation(i=3),), (observation(timestamp=END),),
                     (observation(timestamp="2026-01-31T23:59:59Z"),)]:
            self.reject(3, draft, *rows)

    def test_status_contract(self):
        for row in (observation("other"), observation(raw_text=None), observation("timeout", timestamp=None),
                    observation("not_run", failure_reason=" "), observation("not_run", raw_text="x"),
                    observation("zero_result", failure_reason=None), observation("refusal", failure_reason=None),
                    observation(retry_reason="unexpected"), observation(n=2, retry_reason=None),
                    observation(capture_complete="no"), observation(citation_observable="unknown"),
                    observation(configuration_deviation=" "), observation(failure_reason="bad"),
                    observation(attempt_no=True), observation(timestamp="2026-02-01")):
            self.reject(3, draft, row)

    def test_reason_coverage_and_pending(self):
        row = observation(capture_complete="no", citation_observable="unknown")
        why = row["uncertainty_reasons"]
        why["capture_complete"] = why["citation_observable"] = dict(kind="pending", reason="Truncated")
        data = draft(row)
        self.assertIn("capture_complete", [p["field"] for p in data["pending_items"]])
        why["unknown_key"] = why["capture_complete"]
        self.reject(3, draft, row)
        self.reject(3, draft, dict(observation(), uncertainty_reasons={}))

    def test_citation_limits(self):
        for status in STATES[3:]:
            self.reject(3, draft, observation(status, cites=[citation()]))
        self.reject(3, draft, observation(cites=[citation(2)]), observation(i=2))
        self.reject(3, draft, observation(cites=[citation()], citation_observable="no"))
        self.reject(3, draft, observation(), observation(n=2, cites=[citation()]))
        self.reject(3, draft, observation(cites=[citation(evidence_id="X", evidence_version="1.0.0")]))
        self.reject(3, draft, observation(cites=[citation(), citation(position=2)]))
        item = citation(displayed_url=None, display_status="uncertain")
        self.reject(3, draft, observation(cites=[item]))
        item["uncertainty_reasons"]["display_status"] = dict(kind="unknown", reason="Partial")
        self.assertEqual(draft(observation(cites=[item]))["citations"], [item])

    def test_csv_citation_must_have_first_answer(self):
        for row in (observation("error"), observation("not_run"), observation(i=2)):
            obj = Draft(compact(fixture()))
            self.reject(3, obj.append, "1.0.0", "csv", csv_bytes(row), csv_bytes(citation()), None)
        obj = Draft(compact(fixture()))
        obj.append("1.0.0", "csv", csv_bytes(observation()), None, None)
        self.reject(3, obj.append, "1.0.1", "csv", csv_bytes(observation(n=2)), csv_bytes(citation()), None)

    def test_jsonl_errors(self):
        row = observation()
        valid = lines(row)
        for data in (b"", b"\xef\xbb\xbf"+valid, b"\n"+valid, valid+b"\n\n", b"\xff",
                     b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b" "):
            self.reject(2, list, Readers().rows(data, "RunEnvelope"))
        for item in (None, dict(row, extra=True), dict(row, citations=None),
                     dict(row, attempt_no="1"), dict(row, raw_text=""), dict(row, status=None)):
            self.reject(3, draft, item)
        del row["retry_reason"]
        self.reject(3, draft, row)

    def test_csv_syntax_and_types(self):
        data = csv_bytes(observation())
        header, body = data.split(b"\r\n", 1)
        for bad in (header.replace(b"slot_id", b"Slot_id"), header+b",extra",
                    header.replace(b"run_id", b"slot_id"), header.replace(b"run_id,", b""),
                    header.replace(b"slot_id,run_id", b"run_id,slot_id")):
            self.reject(2, list, Readers().rows(bad+b"\r\n"+body, "RunInput"))
        for bad in (b"\xff", b"", data.replace(b"Tile1", b'Ti"le1'), header+b'\n"open',
                    data.replace(b"Tile1", b""), data.replace(b",1,success", b",01,success"),
                    data.replace(b",1,success", b",true,success"), data.replace(b",1,success", b",1.0,success")):
            self.reject(2, list, Readers().rows(bad, "RunInput"))
        self.assertIs(_convert("false", {"type": "boolean"}), False)
        for bad in ("", "0", "False"):
            self.reject(2, _convert, bad, {"type": "boolean"})

    def test_line_boundary(self):
        data = lines(observation()).ljust(2*1024**2)
        self.assertEqual(len(list(Readers().rows(data+b"\n", "RunEnvelope"))), 1)
        self.reject(5, list, Readers().rows(data+b" ", "RunEnvelope"))

    def test_attempt_boundary(self):
        obj = Draft(compact(fixture()))
        for n in range(1, 10001):
            obj._observe(observation("timeout", n=n), None, "synthetic")
        obj._sequence(obj.events)
        self.assertEqual(len(obj.events), 10000)
        self.reject(5, obj._observe, observation("timeout", i=2), None, "synthetic")
        self.reject(5, draft, observation(n=10001))

    def test_encoded_output_limit(self):
        obj = Draft(compact(fixture()))
        rows = [observation("timeout", n=i, observed_condition_note="中"*340000) for i in range(1, 18)]
        data = lines(*rows)
        self.assertLess(len(data), 32*1024**2)
        obj.append("1.0.0", "jsonl", data, None, None)
        self.reject(5, obj.payload)

    def test_gold_at_first_observation(self):
        spec = fixture()
        gold = spec["gold_snapshots"][0]
        gold["valid_to"] = "2026-02-01T01:00:00Z"
        obj = Draft(compact(spec))
        row = observation(timestamp=gold["valid_to"])
        self.reject(3, obj.append, "1.0.0", "jsonl", lines(row), None, None)
        gold["channel_scope"] = "paper"
        del gold["uncertainty_reasons"]["channel_scope"]
        obj = Draft(compact(spec))
        obj.append("1.0.0", "jsonl", lines(observation(), observation(n=2, timestamp=END)), None, None)
        data = loads(obj.payload()["dataset.json"])
        self.assertIn("gold_snapshot_ids", {p["field"] for p in data["pending_items"]})


class Imports(Local):
    invoke = test_cli.Commands.invoke

    def denied(self, code, fn, *args, **kwargs):
        return super().denied(code, lambda: fn(*args, **kwargs))

    def setUp(self):
        super().setUp()
        self.create()
        self.anchor = digest(self.spec)
        self.input = lines(observation(cites=[citation()]))
        self.ws.write("runs", self.input)

    def ingest(self, **changes):
        options = dict(plan="v1", input="runs", format="jsonl", out="draft",
                       data_version="1.0.0", expected_plan_sha256=self.anchor)
        options.update(changes)
        return import_runs(self.ws, **options)

    def dataset(self, target="draft"):
        return loads((self.root/target/"dataset.json").read_bytes())

    def modify(self, target, files):
        # A synthetic adversary can recompute an untrusted manifest.
        base = self.root/target
        for name, data in files.items():
            (base/name).write_bytes(data)
        paths = sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                       if p.is_file() and p.name != "manifest.sha256")
        control = "".join(f"{digest((base/name).read_bytes())}  {name}\n" for name in paths)
        (base/"manifest.sha256").write_bytes(control.encode())

    def test_equivalent_inputs_and_bytes(self):
        with patch("socket.socket", side_effect=AssertionError), \
             patch("socket.getaddrinfo", side_effect=AssertionError):
            self.assertEqual(self.ingest(), "created")
            self.assertEqual(validate(self.ws, "draft", self.anchor), "matched")
            other = Local()
            other.setUp()
            other.create()
            data, table = csv_bytes(observation()), csv_bytes(citation())
            other.ws.write("runs", data)
            other.ws.write("refs", table)
            import_runs(other.ws, "v1", "runs", "csv", "draft", "1.0.0", self.anchor, "refs")
            self.assertEqual(validate(other.ws, "draft"), "unanchored")
        doc = self.dataset()
        self.assertEqual(doc, loads((other.root/"draft/dataset.json").read_bytes()))
        self.assertEqual(doc["citations"], [citation()])
        self.assertEqual(doc["plan"], fixture())
        self.assertEqual(doc["plan_digest"], self.anchor)
        run, = doc["runs"]
        event, = doc["attempts"]
        self.assertEqual(run["raw_sha256"], sha256(TEXT.encode()).hexdigest())
        self.assertEqual(run["raw_path"], event["raw_path"])
        for root, expected in [(self.root, [self.input]), (other.root, [data, table])]:
            base = root/"draft"
            self.assertEqual((base/run["raw_path"]).read_bytes(), TEXT.encode())
            originals = [p.read_bytes() for p in (base/"provenance").iterdir() if p.suffix != ".json"]
            self.assertCountEqual(originals, expected)
            self.assertIn(f"{digest(TEXT.encode())}  {run['raw_path']}\n".encode(),
                          (base/"manifest.sha256").read_bytes())
        print("equivalence", self.root.name, other.root.name, "raw", run["raw_sha256"],
              "jsonl", digest(self.input), "csv", digest(data), "citations", digest(table))

    def test_inbox_file_and_both(self):
        self.ws.write("data/inbox/ink.txt", TEXT.encode())
        self.ws.write("data/run", lines(observation(raw_input_path="inbox/ink.txt"),
                                       observation(i=2, raw_input_path="inbox/ink.txt", raw_text=None)))
        self.ingest(input="data/run")
        for item in self.dataset()["attempts"]:
            self.assertEqual((self.root/"draft"/item["raw_path"]).read_bytes(), TEXT.encode())
        self.assertEqual(validate(self.ws, "draft", self.anchor), "matched")

    def test_inbox_rejections(self):
        self.ws.write("inbox/wrong.txt", TEXT.replace("\r", "").encode())
        self.ws.write("inbox/invalid.txt", b"\xff")
        for i, (path, rc) in enumerate([("inbox/wrong.txt", 4), ("inbox/absent.txt", 5),
                                       ("inbox/invalid.txt", 2), ("inbox/../a.txt", 4),
                                       ("D:/secret.txt", 4), ("inbox/CON.txt", 4),
                                       ("https://ink.invalid/", 4), ("inbox/a.txt:ads", 4)]):
            name = f"run{i}"
            self.ws.write(name, lines(observation(raw_input_path=path)))
            self.denied(rc, self.ingest, input=name)
        self.assertFalse((self.root/"draft").exists())

    def test_replay_and_parent(self):
        self.ingest()
        before = inventory(self.root/"draft")
        self.assertEqual(self.ingest(), "no_op")
        self.denied(3, self.ingest, out="alias")
        self.denied(3, self.ingest, out="alias", dry_run=True)
        self.denied(3, self.ingest, out="alias", data_version="2.0.0")
        self.denied(3, self.ingest, out="next", parent="draft")
        self.ws.write("extra", lines(observation(), observation(n=2, timestamp=END),
                                     observation(i=2, cites=[citation(2)])))
        opts = dict(out="next", input="extra", data_version="1.1.0", parent="draft")
        self.assertEqual(self.ingest(**opts), "created")
        self.assertEqual(self.ingest(**opts), "no_op")
        self.assertEqual(before, inventory(self.root/"draft"))
        doc = self.dataset("next")
        self.assertEqual((doc["parent_data_version"], doc["data_version"]), ("1.0.0", "1.1.0"))
        self.assertEqual((len(doc["attempts"]), len(doc["runs"]), len(doc["citations"])), (3, 2, 2))
        self.assertEqual(doc["runs"][0], self.dataset()["runs"][0])
        for folder in ("raw", "provenance"):
            for path in (self.root/"draft"/folder).iterdir():
                self.assertEqual(path.read_bytes(), (self.root/"next"/folder/path.name).read_bytes())
        self.assertEqual(validate(self.ws, "next", self.anchor), "matched")
        self.ingest(parent="next", data_version="1.10.0", out="third")
        self.assertEqual(self.dataset("third")["attempts"], doc["attempts"])
        self.denied(3, self.ingest, parent="third", data_version="1.9.0", out="fourth")
        self.assertEqual(validate(self.ws, "third", self.anchor), "matched")

    def test_atomic_conflicts(self):
        (self.root/"occupied").mkdir()
        self.denied(3, self.ingest, out="occupied")
        self.denied(3, self.ingest, out="occupied", dry_run=True)
        self.ingest()
        before = inventory(self.root/"draft")
        for i, row in enumerate([observation(raw_text="different"),
                                 observation(cites=[citation(position=4)])]):
            self.ws.write(f"bad{i}", lines(observation(i=2), row))
            self.denied(3, self.ingest, input=f"bad{i}", parent="draft", data_version="1.0.1", out="next")
        self.ws.write("altered", self.input+b"\n")
        self.denied(3, self.ingest, input="altered")
        self.denied(3, self.ingest, input="altered", dry_run=True)
        self.assertFalse((self.root/"next").exists())
        self.assertEqual(inventory(self.root/"draft"), before)

    def test_tamper_recomputed_manifest(self):
        self.ingest()
        doc = self.dataset()
        run = doc["runs"][0]
        run["timestamp"] = "2026-02-01T01:00:00Z"
        self.modify("draft", {"dataset.json": compact(doc)})
        self.denied(4, validate, self.ws, "draft", self.anchor)
        self.denied(4, self.ingest, parent="draft", out="new", data_version="1.0.1")
        self.denied(4, self.ingest)
        self.assertFalse((self.root/"new").exists())

    def test_raw_and_manifest_tamper(self):
        self.ingest()
        path = self.dataset()["runs"][0]["raw_path"]
        self.modify("draft", {path: b"altered"})
        self.denied(4, validate, self.ws, "draft")
        self.modify("draft", {path: TEXT.encode()})
        self.assertEqual(validate(self.ws, "draft"), "unanchored")
        (self.root/"draft/manifest.sha256").write_bytes(b"invalid")
        self.denied(4, self.ingest, parent="draft", data_version="1.1.0", out="next")

    def test_parent_and_plan_anchor(self):
        self.denied(4, self.ingest, expected_plan_sha256=None)
        self.denied(4, self.ingest, expected_plan_sha256="0"*64)
        self.ingest()
        self.denied(4, validate, self.ws, "draft", "0"*64)
        self.modify("draft", {"plan.json": compact(dict(fixture(), study_id="Other"))})
        self.denied(4, self.ingest, parent="draft", data_version="1.1.0", out="next")
        self.modify("v1", {"plan.json": b"{}"})
        self.denied(4, self.ingest, out="new")

    def test_unsupported_history(self):
        self.ingest()
        for changes in (dict(migration_ref="provenance/old.json"), dict(bundle_state="frozen"),
                        dict(annotation_history=[{}]), dict(run_annotations=[{}])):
            doc = dict(self.dataset(), **changes)
            self.modify("draft", {"dataset.json": compact(doc)})
            self.denied(3, self.ingest, parent="draft", data_version="1.1.0", out="new")
            self.denied(3, validate, self.ws, "draft", self.anchor, True)

    def test_dry_run_and_busy(self):
        before = inventory(self.root)
        with patch.object(self.ws, "write", side_effect=AssertionError), \
             patch.object(self.ws, "commit", side_effect=AssertionError):
            self.assertEqual(self.ingest(dry_run=True), "dry_run")
            self.denied(4, self.ingest, out="v1/provenance/child", dry_run=True)
            self.denied(4, self.ingest, out="staging/child", dry_run=True)
        self.assertEqual(before, inventory(self.root))
        with locked(self.ws, "Pigment"):
            self.assertEqual(self.denied(5, self.ingest), "lock_busy")
            self.assertEqual(self.denied(5, self.ingest, dry_run=True), "lock_busy")
        self.assertFalse((self.root/"draft").exists())

    def test_changed_input_before_commit(self):
        self.ingest()
        before = inventory(self.root/"draft")
        write = self.ws.write

        def change(name, data):
            write(name, data)
            if name.endswith("/manifest.sha256"):
                (self.root/"runs").write_bytes(self.input+b" ")

        with patch.object(self.ws, "write", change):
            self.denied(4, self.ingest, parent="draft", data_version="1.0.1", out="next")
        self.assertFalse((self.root/"next").exists())
        self.assertEqual(inventory(self.root/"draft"), before)

    def test_interruption_io(self):
        for error in (KeyboardInterrupt, OSError):
            with patch.object(self.ws, "commit", side_effect=error):
                with self.assertRaises(error):
                    self.ingest()
            self.assertFalse((self.root/"draft").exists())
            self.assertFalse(list((self.root/"locks").iterdir()))
        self.assertEqual(len(list((self.root/"staging").iterdir())), 2)

    def test_file_batch_limits(self):
        batch = Batch(self.ws)
        for i, mb in enumerate((32, 32, 32, 4)):
            name = f"part{i}"
            self.ws.write(name, b" "* (mb*1024**2))
            self.assertEqual(len(batch.read(name).data), mb*1024**2)
        self.assertEqual(batch.remaining, 0)
        self.denied(5, batch.read, "runs")
        with (self.root/"part0").open("ab") as stream:
            stream.write(b"x")
        self.denied(5, self.ingest, input="part0")

    def test_cli(self):
        args = ("--plan", "v1", "--input", "runs", "--format", "jsonl",
                "--out", "draft", "--data-version", "1.0.0")
        self.invoke(4, "import", *args)
        args += ("--expected-plan-sha256", self.anchor)
        self.invoke(2, "import", *args, "--citations", "HIDDEN")
        self.invoke(0, "import", *args, "--dry-run")
        self.assertFalse((self.root/"draft").exists())
        self.invoke(0, "import", *args)
        self.assertEqual(self.invoke(0, "import", *args)["diagnostics"][0]["code"], "no_op")
        bundle = ("--bundle", "draft")
        self.assertEqual(self.invoke(0, "validate", *bundle)["status"], "diagnostic_only")
        self.invoke(4, "validate", *bundle, "--require-frozen")
        bundle += ("--expected-plan-sha256", self.anchor)
        self.assertEqual(self.invoke(0, "validate", *bundle)["anchor_status"], "matched")
        self.invoke(3, "validate", *bundle, "--require-frozen")
        self.ws.write("csv", csv_bytes(observation(i=2)))
        self.ws.write("refs", csv_bytes(citation(2)))
        self.invoke(0, "import", "--plan", "v1", "--input", "csv", "--format", "csv",
                    "--citations", "refs", "--parent", "draft", "--out", "second",
                    "--data-version", "1.0.1", "--expected-plan-sha256", self.anchor)
        self.assertEqual(len(self.dataset("second")["runs"]), 2)


    def test_recheck_raw_citation_and_parent(self):
        self.ingest()
        self.ws.write("table", csv_bytes(observation(i=2, raw_input_path="inbox/ink.txt")))
        self.ws.write("inbox/ink.txt", TEXT.encode())
        self.ws.write("refs", csv_bytes(citation(2)))
        options = dict(parent="draft", input="table", citations="refs", format="csv",
                       out="next", data_version="1.0.1", dry_run=True)
        for name in ("inbox/ink.txt", "refs", "draft/manifest.sha256", "v1/plan.json"):
            source = self.root/name
            original = source.read_bytes()
            recheck = self.ws.recheck

            def changed(item):
                if item.name == name:
                    source.write_bytes(original + b"x")
                recheck(item)

            with patch.object(self.ws, "recheck", changed):
                self.denied(4, self.ingest, **options)
            self.assertEqual(source.read_bytes(), original+b"x")
            source.write_bytes(original)
            self.assertFalse((self.root/"next").exists())

    def test_resources_include_all_files(self):
        self.ingest()
        self.ws.write("table", csv_bytes(observation(i=2, raw_input_path="inbox/ink.txt")))
        self.ws.write("inbox/ink.txt", TEXT.encode())
        self.ws.write("refs", csv_bytes(citation(2)))
        names = ["table", "inbox/ink.txt", "refs", "draft", "v1"]
        total = sum(p.stat().st_size for name in names
                    for p in [self.root/name, *(self.root/name).rglob("*")] if p.is_file())
        options = dict(parent="draft", input="table", citations="refs", format="csv",
                       out="next", data_version="1.0.1", dry_run=True)
        with patch("geo_eval.storage.imports.BATCH_LIMIT", total):
            self.assertEqual(self.ingest(**options), "dry_run")
        with patch("geo_eval.storage.imports.BATCH_LIMIT", total-1):
            self.assertEqual(self.denied(5, self.ingest, **options), "resource_limit")

    def test_cli_redaction(self):
        self.ws.write("bad", b'{"HIDDEN":"HIDDEN"}\n')
        args = ("--plan", "v1", "--input", "bad", "--format", "jsonl", "--out", "new",
                "--data-version", "1.0.0", "--expected-plan-sha256")
        self.invoke(4, "import", *args, "0"*64)
        issue = self.invoke(3, "import", *args, self.anchor)["diagnostics"][0]
        self.assertIn("line 1", issue["input_location"])
        self.invoke(2, "import", *args, self.anchor, "--format", "csv")
        self.assertFalse((self.root/"new").exists())

    def test_workspace_version_identity(self):
        (self.root/"versions").mkdir()
        self.ingest(out="versions/first")
        self.denied(3, self.ingest)
        self.denied(4, self.ingest, out="manifest.sha256")
        self.denied(4, self.ingest, out="versions/first/raw/new")
        self.assertEqual(validate(self.ws, "versions/first"), "unanchored")


    def test_inbox_rejects_multiple_links_by_signature(self):
        from geo_eval.storage import resolver
        from types import SimpleNamespace

        self.ws.write("withraw", lines(observation(raw_input_path="inbox/ink.txt")))
        self.ws.write("inbox/ink.txt", TEXT.encode())
        inode = (self.root/"inbox/ink.txt").stat().st_ino
        signature = resolver._signature

        def simulate(info):
            if info.st_ino == inode:
                return signature(SimpleNamespace(st_mode=info.st_mode, st_nlink=2))
            return signature(info)

        with patch.object(resolver, "_signature", simulate):
            self.assertEqual(self.denied(4, self.ingest, input="withraw"), "unsafe_path")
        self.assertFalse((self.root/"draft").exists())

    def test_import_token_rechecked(self):
        write = self.ws.write

        def change(name, data):
            write(name, data)
            if name.endswith("/manifest.sha256"):
                lock, = (self.root/"locks").iterdir()
                lock.write_bytes(b"other")

        with patch.object(self.ws, "write", change):
            self.denied(4, self.ingest)
        self.assertFalse((self.root/"draft").exists())
        lock, = (self.root/"locks").iterdir()
        self.assertEqual(lock.read_bytes(), b"other")
