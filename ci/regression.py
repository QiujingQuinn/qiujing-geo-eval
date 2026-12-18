"""Run the same test IDs in independent source and wheel processes."""
import hashlib
import json
import os
from pathlib import Path
import sys
import sysconfig
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
PIN = "e974472adda57019c3cb5136f78f5538982bfdaaf131739eefc03880f84df68e"
CREATION = {"test_storage.Security.test_real_" + name
            for name in ("hardlink", "symlink", "junction")}


def flatten(suite):
    for case in suite:
        if isinstance(case, unittest.TestSuite):
            yield from flatten(case)
        else:
            yield case


def main(mode, focus=False, workspace=None):
    start = time.monotonic()
    assert sys.flags.isolated and not sys.flags.optimize
    assert mode in ("source", "installed")
    src = ROOT / "src"
    if mode == "source":
        sys.path.insert(0, str(src))
        expected = src
    else:
        expected = Path(sysconfig.get_path("purelib"))
        assert expected.is_relative_to(sys.prefix)
        assert src not in [Path(p).resolve() for p in sys.path]
        assert not os.environ.get("PYTHONPATH")
    import geo_eval
    cases = list(flatten(unittest.defaultTestLoader.discover(str(ROOT / "tests"))))
    if workspace is not None and os.name == "nt":
        import test_storage
        assert workspace.is_absolute() and workspace.is_dir()
        assert not workspace.is_relative_to(ROOT)
        import runpy
        runpy.run_path(str(ROOT / "ci/qualify.py"))["windows_probe"](mode, workspace)
        test_storage.ROOT = workspace
        print("NTFS test workspace", workspace, flush=True)
    import test_entry
    print(mode, sys.executable, sys.version, geo_eval.__file__, test_entry.CLI, flush=True)
    if mode == "installed":
        assert "sys.path.insert" not in test_entry.CLI
    ids = {t.id() for t in cases}
    assert len(ids) == len(cases) == 353 and CREATION <= ids
    applicable = ids - CREATION
    assert hashlib.sha256("\n".join(sorted(applicable)).encode()).hexdigest() == PIN
    selected = [t for t in cases if t.id() in applicable and
                (not focus or t.id().split(".")[0] in {"test_entry", "test_contract", "test_release", "test_cli"})]
    print("separate real link checks", sorted(CREATION), flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(selected))
    for name, module in sys.modules.items():
        if name == "geo_eval" or name.startswith("geo_eval."):
            assert Path(module.__file__).resolve().is_relative_to((expected / "geo_eval").resolve())
    from test_storage import Local
    allowed = {t.id() for t in selected if os.name != "nt" and isinstance(t, Local)}
    skipped = {t.id() for t, reason in result.skipped}
    print(json.dumps(dict(mode=mode, discovered=len(ids), selected=len(selected),
                          run=result.testsRun, failures=len(result.failures),
                          errors=len(result.errors), skipped=sorted(skipped),
                          elapsed=time.monotonic()-start)), flush=True)
    if not result.wasSuccessful() or result.testsRun != len(selected) or skipped != allowed:
        raise SystemExit(1)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["source", "installed"])
    parser.add_argument("--focus", action="store_true")
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    main(args.mode, args.focus, args.workspace)
