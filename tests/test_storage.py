from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import unittest
from unittest.mock import patch

import geo_eval.storage
from geo_eval.operations import plan, validate
from geo_eval.contract import loads
from geo_eval.planner import prepare, compare
from geo_eval.storage import Workspace, locked
from geo_eval.storage.manifest import manifest, parse, verified
from geo_eval.validation.diagnostics import Failure
from test_fixture import fixture, compact


def digest(data):
    return hashlib.sha256(data).hexdigest()


CODE_ROOT = Path(geo_eval.storage.__file__).absolute().parents[3]
ROOT = Path(__file__).absolute().parents[2] / "04-M2-Test-Workspace"


class Local(unittest.TestCase):
    def setUp(self):
        if os.name != "nt":
            self.skipTest("Local NTFS tests require Windows.")
        self.outer = Workspace(ROOT)
        self.name = "case-" + secrets.token_hex(10)
        self.root = ROOT / self.name
        self.root.mkdir(mode=0o700)
        self.ws = Workspace(self.root)
        self.spec = compact(fixture())
        self.ws.write("inbox/spec", self.spec)

    def denied(self, code, fn, *args):
        with self.assertRaises(Failure) as ctx:
            fn(*args)
        self.assertEqual(ctx.exception.exit_code, code)
        return ctx.exception.code

    def create(self):
        return plan(self.ws, "inbox/spec", "v1")


def inventory(path):
    """Names, identities and exact content of a small synthetic tree."""
    result = {}
    for item in path.iterdir():
        info = item.lstat()
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise AssertionError("Unexpected reparse point in the protected tree")
        body = inventory(item) if stat.S_ISDIR(info.st_mode) else item.read_bytes()
        result[item.name] = (info.st_dev, info.st_ino, body)
    return result


class WorkspaceBoundary(Local):
    def test_snapshot_descendant(self):
        self.create()
        snapshot = self.root/"v1"
        before = inventory(snapshot)
        self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")
        for path in (snapshot, snapshot/"provenance"):
            with self.subTest(path=path):
                self.assertEqual(self.denied(4, Workspace, path), "unsafe_path")
        self.assertEqual(before, inventory(snapshot))
        self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")

    def test_ancestor_marker_rechecked(self):
        nested = self.root/"a/b/c"
        nested.mkdir(parents=True)
        active = Workspace(nested)
        active.write("input", self.spec)
        # A marker appeared after this workspace was opened.
        (self.root/"a/manifest.sha256").write_bytes(b"")
        before = inventory(self.root)
        self.denied(4, Workspace, nested)
        self.denied(4, plan, active, "input", "next")
        self.assertEqual(before, inventory(self.root))

    def test_reserved_subtrees(self):
        for name in ("locks", "Staging", "independent-anchors", ".git", ".venv"):
            with self.subTest(name=name):
                path = self.root/"nested"/name
                (path/"child").mkdir(parents=True)
                before = inventory(self.root)
                self.denied(4, Workspace, path)
                self.denied(4, Workspace, path/"child")
                self.denied(4, plan, self.ws, "inbox/spec", f"nested/{name}/child/next")
                self.assertEqual(before, inventory(self.root))

    def test_snapshot_output_from_outer_workspace(self):
        child = self.root/"case"
        child.mkdir()
        ws = Workspace(child)
        ws.write("spec", self.spec)
        plan(ws, "spec", "v1")
        before = inventory(self.root)
        self.denied(4, plan, self.ws, "inbox/spec", "case/v1/provenance/next")
        self.assertEqual(before, inventory(self.root))
        self.assertFalse((self.root/"locks").exists())

    def test_independent_children(self):
        self.create()
        for name in ("provenance", "staging-copy", "interlocks", "ordinary/test"):
            child = self.root/name
            child.mkdir(parents=True)
            independent = Workspace(child)
            independent.write("input", self.spec)
            self.assertEqual(plan(independent, "input", "new"), "created")
            self.assertEqual(validate(independent, "new", digest(self.spec)), "matched")
        self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")


class Security(Local):
    def test_lexical(self):
        for value in ["../abc", r"abc\..\xy", "/tmp", "C:tmp", r"Z:\escape", r"\\server\file",
                      r"\\?\C:\file", r"\\.\COM1", "a:stream", "a//b", "a/.", "file ", "file.",
                      "prn.exe", "NUL .x", "LPT².ini", "com9", "aux", "locks/file", "staging/dir",
                      str(ROOT / "sibling")]:
            with self.subTest(value=value):
                self.denied(4, self.ws.name, value)
        self.denied(4, Workspace, CODE_ROOT)
        self.assertEqual(self.ws.name(self.root / "inbox/spec"), "inbox/spec")

    def test_ancestor_of_checkout(self):
        self.denied(4, Workspace, CODE_ROOT.parent)

    def test_collisions(self):
        self.denied(4, self.ws.read, "inbox/SPEC")
        self.ws.write("é", b"a")
        self.denied(4, self.ws.write, "e\u0301", b"x")
        self.denied(4, manifest, {"É/x": b"", "e\u0301/y": b""})

    def test_non_regular(self):
        self.denied(4, self.ws.read, "inbox")

    @contextmanager
    def real_link(self, kind):
        """Record fixture, identity, rejection and preservation independently."""
        state = self.link_state = dict(kind=kind, created=False, identity="not_run",
                                       rejection="not_run", unchanged="not_run")
        self.assertEqual(self.create(), "created")
        self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")
        snapshot = inventory(self.root/"v1")
        original = inventory(self.root/"inbox")
        target = self.root/("inbox" if kind == "junction" else "inbox/spec")
        link = self.root/{"junction": "junction", "symlink": "link", "hardlink": "other"}[kind]
        info = target.stat()
        state.update(target=str(target), link=str(link), volume=info.st_dev, file_id=info.st_ino)
        try:
            if kind == "junction":
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            elif kind == "hardlink":
                self.assertEqual(info.st_nlink, 1)
                os.link(target, link)
            else:
                os.symlink(target, link)
        except OSError as err:
            state.update(winerror=err.winerror, errno=err.errno, exception=repr(err))
            if kind == "symlink" and (isinstance(err, PermissionError) or err.winerror == 1314):
                self.skipTest(f"os.symlink({target!s}, {link!s}) {err!r} winerror={err.winerror}")
            raise
        state.update(created=True, identity="checking")
        meta = link.lstat()
        state.update(attributes=meta.st_file_attributes, tag=meta.st_reparse_tag,
                     link_id=meta.st_ino, count=meta.st_nlink)
        if kind == "hardlink":
            self.assertFalse(meta.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            self.assertTrue(stat.S_ISREG(meta.st_mode))
            self.assertEqual(meta.st_nlink, 2)
            self.assertEqual(target.stat().st_nlink, 2)
        else:
            self.assertTrue(meta.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if kind == "junction":
                self.assertTrue(link.is_junction())
                self.assertEqual(meta.st_reparse_tag, stat.IO_REPARSE_TAG_MOUNT_POINT)
            else:
                self.assertTrue(link.is_symlink())
                self.assertEqual(meta.st_reparse_tag, stat.IO_REPARSE_TAG_SYMLINK)
        self.assertTrue(info.st_ino)
        self.assertTrue(link.samefile(target))
        self.assertTrue(os.path.samestat(info, link.stat()))
        names = set(self.root.iterdir())
        state["manifest_sha256"] = digest(snapshot["manifest.sha256"][2])
        state["original_sha256"] = digest(original["spec"][2])
        state.update(identity="confirmed", rejection="checking")
        try:
            yield target
            state.update(rejection="passed", code="unsafe_path", exit_code=4)
        finally:
            state["unchanged"] = "checking"
            self.assertEqual(set(self.root.iterdir()), names)
            self.assertTrue(os.path.samestat(meta, link.lstat()))
            self.assertTrue(os.path.samestat(info, target.stat()))
            self.assertTrue(link.samefile(target))
            if kind == "hardlink":
                self.assertEqual(target.stat().st_nlink, 2)
            self.assertEqual(original, inventory(self.root/"inbox"))
            self.assertEqual(snapshot, inventory(self.root/"v1"))
            self.assertEqual(validate(self.ws, "v1", digest(self.spec)), "matched")
            state["unchanged"] = "passed"

    def test_real_hardlink(self):
        with self.real_link("hardlink"):
            self.assertEqual(self.denied(4, self.ws.read, "inbox/spec"), "unsafe_path")
            self.assertEqual(self.denied(4, self.ws.read, "other"), "unsafe_path")

    def test_real_ads(self):
        stream = Path(str(self.root/"inbox/spec") + ":extra")
        with stream.open("xb") as f:
            f.write(b"synthetic")
        self.denied(4, self.ws.read, "inbox/spec")

    def test_changed_file(self):
        source = self.ws.read("inbox/spec")
        os.rename(self.root/"inbox/spec", self.root/"original")
        self.ws.write("inbox/spec", self.spec)
        self.denied(4, self.ws.recheck, source)

    def test_changed_parent(self):
        os.rename(self.root/"inbox", self.root/"old")
        (self.root/"inbox").mkdir()
        (self.root/"inbox/spec").write_bytes(self.spec)
        self.denied(4, self.ws.read, "inbox/spec")

    def test_real_junction(self):
        with self.real_link("junction") as target:
            self.assertEqual(self.denied(4, self.ws.read, "junction/spec"), "unsafe_path")
            self.assertEqual(self.denied(4, Workspace, self.root/"junction"), "unsafe_path")
            self.assertEqual(self.denied(4, self.ws.write, "junction/write", b"x"), "unsafe_path")
            self.assertFalse((target/"write").exists())

    def test_real_symlink(self):
        with self.real_link("symlink"):
            self.assertEqual(self.denied(4, self.ws.read, "link"), "unsafe_path")

    def test_real_access_denied(self):
        import ctypes
        import msvcrt
        from geo_eval.storage.windows import opened
        with opened(self.root/"inbox/spec") as fd:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            count = ctypes.c_ulong()
            ok = kernel.WriteFile(ctypes.c_void_p(msvcrt.get_osfhandle(fd)),
                                  b"x", 1, ctypes.byref(count), None)
            self.assertFalse(ok)
            self.assertEqual(ctypes.get_last_error(), 5)
        self.assertEqual(self.ws.read("inbox/spec").data, self.spec)

    def test_exclusive_handle(self):
        from geo_eval.storage.windows import opened
        with opened(self.root/"inbox/spec"):
            with self.assertRaises(PermissionError):
                (self.root/"inbox/spec").open("wb")
        self.assertEqual((self.root/"inbox/spec").read_bytes(), self.spec)


class Integrity(Local):
    def test_manifest_format(self):
        raw = manifest({"z": b"a", "x": b"b\r\n"})
        self.assertEqual(raw, (digest(b"b\r\n")+"  x\n"+digest(b"a")+"  z\n").encode())
        for bad in [raw+raw, raw[:-1], raw.upper(), raw.replace(b"\n", b"\r\n"),
                    raw.replace(b"  ", b" "), b"".join(reversed(raw.splitlines(True))),
                    raw.replace(b"  x", b"  ../x"), raw.replace(b"  x", b"  manifest.sha256"),
                    raw.replace(b"  x", b"  a:stream"), b"\xff"]:
            self.denied(4, parse, bad)

    def test_unknown(self):
        self.create()
        self.ws.write("v1/extra", b"x")
        self.denied(4, validate, self.ws, "v1")

    def test_tamper(self):
        self.create()
        (self.root/"v1/plan.json").write_bytes(self.spec+b" ")
        self.denied(4, validate, self.ws, "v1")
        self.denied(4, self.create)

    def test_manifest_omission(self):
        self.create()
        control = self.root/"v1/manifest.sha256"
        raw = control.read_bytes()
        for modified in [raw.partition(b"\n")[2], b"0"*64+raw[64:], raw+raw]:
            control.write_bytes(modified)
            self.denied(4, validate, self.ws, "v1")

    def test_listed_unknown(self):
        self.create()
        control = self.root/"v1/manifest.sha256"
        self.ws.write("v1/z", b"z")
        control.write_bytes(control.read_bytes()+manifest({"z": b"z"}))
        self.denied(4, validate, self.ws, "v1")

    def test_rebuilt_internal(self):
        self.create()
        root = self.root / "v1"
        files = {n: (root/n).read_bytes() for n in parse((root/"manifest.sha256").read_bytes())}
        files["plan-sha256.txt"] = b"3"*64+b"\n"
        (root/"plan-sha256.txt").write_bytes(files["plan-sha256.txt"])
        (root/"manifest.sha256").write_bytes(manifest(files))
        self.denied(4, validate, self.ws, "v1")

    def test_joint_deletion(self):
        external = digest(self.spec)
        p = fixture()
        projection = dict(plan=p, runs=[{"slot_id": s["slot_id"]} for s in p["slots"]])
        for version in ("before", "after"):
            if version == "after":
                p["slots"].pop()
                projection["runs"].pop()
            body = compact(p)
            files = {"plan.json": body, "plan-sha256.txt": (digest(body)+"\n").encode(),
                     "dataset.json": compact(projection)}
            for name, data in files.items():
                self.ws.write(version+"/"+name, data)
            self.ws.write(version+"/manifest.sha256", manifest(files))
            actual = verified(self.ws, version, [set(files)])
            candidate = prepare(actual["plan.json"])
            observed = loads(actual["dataset.json"])
            self.assertEqual(compare(candidate, None, observed), "unanchored")
            if version == "before":
                self.assertEqual(compare(candidate, external, observed), "matched")
            else:
                self.assertEqual(self.denied(4, compare, candidate, external, observed), "anchor_mismatch")
            # A dataset projection is an unknown payload in a plan bundle.
            self.denied(4, validate, self.ws, version, external)

    def test_batch_bound(self):
        self.denied(5, self.ws.read, "inbox/spec", len(self.spec)-1)


class Transactions(Local):
    def test_lock(self):
        with locked(self.ws, "Pigment") as lock:
            meta = json.loads(lock.data)
            self.assertEqual(len(meta["token"]), 64)
            self.assertTrue(meta["operator"] and meta["created_at"])
            self.assertEqual(self.denied(5, self.create), "lock_busy")
        self.assertFalse((self.root/lock.name).exists())

    def test_wrong_token_before_commit(self):
        from geo_eval.storage.manifest import manifest as make_manifest
        def interfere(files):
            lock, = (self.root/"locks").iterdir()
            lock.write_bytes(b"changed")
            return make_manifest(files)
        with patch("geo_eval.storage.build_manifest", interfere):
            self.denied(4, self.create)
        self.assertFalse((self.root/"v1").exists())
        lock, = (self.root/"locks").iterdir()
        self.assertEqual(lock.read_bytes(), b"changed")

    def test_token(self):
        with self.assertRaises(Failure) as ctx:
            with locked(self.ws, "Pigment") as lock:
                (self.root/lock.name).write_bytes(b"stale")
        self.assertEqual(ctx.exception.exit_code, 4)
        self.assertEqual((self.root/lock.name).read_bytes(), b"stale")
        self.denied(5, self.create)

    def test_noop_conflict(self):
        self.assertEqual(self.create(), "created")
        path = self.root/"v1/plan.json"
        info = path.stat()
        self.assertEqual(self.create(), "no_op")
        for raw in (self.spec+b"\n", self.spec.replace(b"Dry", b"Wet")):
            (self.root/"inbox/spec").write_bytes(raw)
            self.denied(3, self.create)
        self.assertEqual((info.st_ino, self.spec), (path.stat().st_ino, path.read_bytes()))
        self.denied(4, plan, self.ws, "inbox/spec", "v1/another")
        self.denied(4, Workspace, self.root/"v1")

    def test_interrupt(self):
        with patch.object(self.ws, "commit", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.create()
        self.assertFalse((self.root/"v1").exists())
        self.assertTrue(any((self.root/"staging").iterdir()))

    def test_io(self):
        write = self.ws.write

        def fail(name, data):
            if name.endswith("plan.json"):
                raise PermissionError
            write(name, data)
        with patch.object(self.ws, "write", fail), self.assertRaises(PermissionError):
            self.create()
        self.assertFalse((self.root/"v1").exists())

    def test_competing_commit(self):
        rename = os.rename

        def compete(src, dst):
            dst.mkdir()
            rename(src, dst)
        with patch("os.rename", compete):
            self.denied(3, self.create)
        self.assertEqual(list((self.root/"v1").iterdir()), [])

    def test_input_changed_before_commit(self):
        check = self.ws.recheck

        def change(source):
            if source.name == "inbox/spec":
                (self.root/source.name).write_bytes(self.spec.replace(b"Dry", b"Wet"))
            check(source)
        with patch.object(self.ws, "recheck", change):
            self.denied(4, self.create)
        self.assertFalse((self.root/"v1").exists())
