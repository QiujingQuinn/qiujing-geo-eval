"""Exercise real NTFS links in new synthetic inventories, never in the checkout."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import sysconfig
import time

import geo_eval
from geo_eval.storage import Workspace
from geo_eval.storage.analysis import AnalysisBatch
from geo_eval.validation.diagnostics import Failure


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(path):
    st = path.lstat()
    return (st.st_dev, st.st_ino, st.st_nlink, st.st_reparse_tag,
            st.st_size, st.st_mtime_ns)


def probe(root, kind):
    from _winapi import CreateJunction

    state = dict(kind=kind, created=False, entered=False, rejection="not_run")
    folder = root / kind
    folder.mkdir()
    target = root / (kind + "-target")
    leaf = folder / "z"
    original = b"synthetic target\n"
    if kind == "junction":
        target.mkdir()
    file = target / "proof.txt" if kind == "junction" else target
    file.write_bytes(original)
    files = {f"item{i:03}.txt": str(i).encode() for i in range(256)}
    for name, data in files.items():
        (folder / name).write_bytes(data)
    files["z/proof.txt" if kind == "junction" else "z"] = original
    control = "".join(f"{digest(data)}  {name}\n"
                      for name, data in sorted(files.items())).encode()
    (folder / "manifest.sha256").write_bytes(control)
    state.update(count=len(files), manifest=digest(control), target=digest(original))
    pre = identity(file)
    try:
        if kind == "junction":
            CreateJunction(str(target), str(leaf))
        elif kind == "symlink":
            os.symlink(target, leaf)
        else:
            os.link(target, leaf)
    except OSError as error:
        state.update(winerror=error.winerror, errno=error.errno)
        assert pre == identity(file) and file.read_bytes() == original
        assert (folder / "manifest.sha256").read_bytes() == control
        return state
    state["created"] = True
    assert leaf.samefile(target) and pre[:2] == identity(file)[:2]
    if kind == "hardlink":
        assert pre[2] == 1 and identity(file)[2] == 2 and not leaf.is_symlink()
    else:
        tag = (stat.IO_REPARSE_TAG_SYMLINK if kind == "symlink"
               else stat.IO_REPARSE_TAG_MOUNT_POINT)
        assert identity(leaf)[3] == tag

    def snapshot():
        assert leaf.samefile(target)
        assert file.read_bytes() == original
        assert (folder / "manifest.sha256").read_bytes() == control
        assert {p.name for p in folder.iterdir()} == {n.split('/')[0] for n in files} | {"manifest.sha256"}
        for name, data in files.items():
            if not name.startswith('z'):
                assert (folder / name).read_bytes() == data
        return [identity(p) for p in (target, file, leaf, *sorted(folder.iterdir()))]

    before = snapshot()
    state.update(link=identity(leaf), source=identity(file))

    class Observed(AnalysisBatch):
        def _pass(self, base, hashes, first):
            assert first and hashes == {n: digest(b) for n, b in files.items()}
            state["entered"] = True
            print("AnalysisBatch._pass", kind, base, len(hashes), first, flush=True)
            return super()._pass(base, hashes, first)

    try:
        Observed(Workspace(root)).frozen_files(kind, set(files))
    except Failure as exc:
        assert state["entered"] and (exc.exit_code, exc.code) == (4, "unsafe_path")
        state.update(rejection=exc.code, exit=exc.exit_code)
    else:
        raise AssertionError("a link was accepted")
    finally:
        assert before == snapshot()
        state["unchanged"] = True
    return state


if __name__ == "__main__":
    assert sys.flags.isolated and not sys.flags.optimize and os.name == "nt"
    assert Path(geo_eval.__file__).resolve().is_relative_to(Path(sysconfig.get_path("purelib")).resolve())
    root = Path(sys.argv[1]).resolve() / ("bulk-" + secrets.token_hex(8))
    import runpy
    root.mkdir(mode=0o700)
    runpy.run_path(str(Path(__file__).with_name("qualify.py")))["windows_probe"]("bulk", root)
    print(sys.executable, geo_eval.__file__, root)
    states = []
    for kind in ("symlink", "junction", "hardlink"):
        start = time.monotonic()
        result = probe(root, kind)
        result["seconds"] = time.monotonic() - start
        print(json.dumps(result), flush=True)
        states.append(result)
    sys.exit(0 if all(s["entered"] and s["unchanged"] for s in states) else 2)
