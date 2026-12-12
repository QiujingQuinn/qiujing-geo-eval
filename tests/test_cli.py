import json
import subprocess
import sys
from unittest.mock import patch

from geo_eval.operations import plan, validate
from geo_eval.validation import check
from test_fixture import queries_csv, fixture, compact
from test_storage import Local, digest

ENTRY = ("import sys,runpy; sys.path.insert(0,'src'); "
         "runpy.run_module('geo_eval',run_name='__main__')")


class Commands(Local):
    def invoke(self, rc, operation, *args):
        result = subprocess.run([sys.executable, "-IB", "-X", "utf8", "-c", ENTRY,
                                 "--workspace", str(self.root), "--json", operation, *args],
                                capture_output=True)
        self.assertEqual(result.returncode, rc, result.stdout)
        self.assertEqual(result.stderr, b"")
        self.assertTrue(result.stdout.endswith(b"\n"))
        self.assertEqual(result.stdout.count(b"\n"), 1)
        self.assertNotIn(b"\r", result.stdout)
        self.assertNotIn(b"HIDDEN", result.stdout)
        self.assertNotIn(str(self.root).encode(), result.stdout)
        self.assertEqual(check(result.stdout, "DiagnosticReport").exit_code, 0)
        data = json.loads(result.stdout)
        self.assertEqual((data["operation"], data["exit_code"]), (operation, rc))
        if rc:
            self.assertEqual(data["status"], "error")
        return data

    def test_provenance_workspace_rejected_before_write(self):
        from test_storage import inventory
        self.create()
        bundle = self.root/"v1"
        before = inventory(bundle)
        self.root = bundle/"provenance"
        result = self.invoke(4, "plan", "--spec", "spec.json", "--out", "next")
        self.assertEqual(result["diagnostics"][0]["code"], "unsafe_path")
        self.assertEqual(before, inventory(bundle))
        self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")

    def test_commands(self):
        args = ("--spec", "inbox/spec", "--out", "snapshot")
        result = self.invoke(0, "plan", *args)
        self.assertEqual(result["anchor_status"], "unanchored")
        self.assertEqual((self.root/"snapshot/plan.json").read_bytes(), self.spec)
        self.assertEqual((self.root/"snapshot/plan-sha256.txt").read_bytes(),
                         (digest(self.spec)+"\n").encode())
        self.assertEqual(self.invoke(0, "plan", *args)["diagnostics"][0]["code"], "no_op")
        bundle = ("--bundle", "snapshot")
        result = self.invoke(0, "validate", *bundle)
        self.assertEqual((result["status"], result["anchor_status"]), ("diagnostic_only","unanchored"))
        anchored = (*bundle, "--expected-plan-sha256", digest(self.spec))
        result = self.invoke(0, "validate", *anchored)
        self.assertEqual((result["status"], result["anchor_status"]), ("ok", "matched"))
        self.assertEqual(result["diagnostics"][0]["code"], "plan_only")
        self.invoke(4, "validate", *bundle, "--require-frozen")
        blocked = self.invoke(3, "validate", *anchored, "--require-frozen")
        self.assertEqual(blocked["anchor_status"], "matched")
        bad = self.invoke(4, "validate", *bundle, "--expected-plan-sha256", "0"*64)
        self.assertEqual(bad["anchor_status"], "mismatch")

    def test_cli_csv(self):
        obj = fixture()
        csv = queries_csv(obj["queries"].pop())
        self.ws.write("queries.csv", csv)
        self.ws.write("empty.json", compact(obj))
        self.invoke(0, "plan", "--spec", "empty.json", "--queries", "queries.csv", "--out", "new")
        self.assertEqual((self.root/"new/provenance/queries.csv").read_bytes(), csv)
        self.assertEqual((self.root/"new/plan.json").read_bytes(), self.spec)

    def test_errors(self):
        for rc, spec in [(5, "missing"), (4, "../HIDDEN"), (4, "AUX")]:
            self.invoke(rc, "plan", "--spec", spec, "--out", "new")
        self.invoke(2, "plan", "--spec", "HIDDEN")
        self.invoke(2, "plan", "--spec", "inbox/spec", "--out", "new", "--out", "bad")
        self.invoke(4, "plan", "--spec", "inbox/spec", "--out", "locks/new")
        self.ws.write("invalid", b'{"$ref":"https://HIDDEN.invalid/schema"}')
        self.invoke(3, "plan", "--spec", "invalid", "--out", "new")
        self.assertFalse((self.root/"new").exists())

    def test_many_errors(self):
        self.ws.write("broken", compact(dict(fixture(), slots=[None]*1001)))
        data = self.invoke(5, "plan", "--spec", "broken", "--out", "never")
        self.assertEqual(len(data["diagnostics"]), 1000)
        self.assertIn("1001", data["diagnostics"][-1]["message"])

    def test_offline(self):
        with patch("socket.socket", side_effect=AssertionError), \
             patch("socket.getaddrinfo", side_effect=AssertionError):
            plan(self.ws, "inbox/spec", "new")
            self.assertEqual(validate(self.ws, "new", digest(self.spec)), "matched")
