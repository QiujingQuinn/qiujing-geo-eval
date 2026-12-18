import subprocess
import sys
import sysconfig

import geo_eval
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def child_import():
    """Repeat the parent's import mode and verify the child's package origin."""
    origin = Path(geo_eval.__file__).resolve()
    checkout = ROOT / "src"
    source = origin == (checkout / "geo_eval/__init__.py").resolve()
    location = checkout if source else Path(sysconfig.get_path("purelib"))
    expected = (location / "geo_eval/__init__.py").resolve()
    if origin != expected:
        raise RuntimeError("Unexpected test package location")
    code = "import sys, runpy; from pathlib import Path; "
    if source:
        code += f"sys.path.insert(0, {str(checkout)!r}); "
    else:
        code += f"assert {str(checkout)!r} not in sys.path; "
    return code + f"import geo_eval; assert Path(geo_eval.__file__).resolve() == Path({str(expected)!r}); "


CLI = child_import() + "runpy.run_module('geo_eval',run_name='__main__')"


class Entry(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-IB", "-c", CLI, *args],
                              cwd=ROOT, capture_output=True)

    def test_help(self):
        p = self.cli("--help")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertIn(b"--version", p.stdout)
        self.assertNotIn(b"validate", p.stdout)
        self.assertNotIn(b"unreleased", p.stdout.lower())

    def test_version(self):
        p = self.cli("--version")
        self.assertEqual((p.returncode, p.stdout.strip(), p.stderr),
                         (0, b"geo-eval 0.1.0", b""))
        project = tomllib.loads((ROOT/"pyproject.toml").read_text("utf-8"))["project"]
        self.assertEqual((project["name"], project["version"]), ("qiujing-geo-eval", "0.1.0"))

    def test_usage(self):
        for args in [(), ("validate", "HIDDEN"), ("--ver",), ("--help", "HIDDEN")]:
            p = self.cli(*args)
            self.assertEqual((p.returncode, p.stdout), (2, b""))
            self.assertNotIn(b"HIDDEN", p.stderr)

    def test_git_boundary(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout

        self.assertEqual(Path(git("rev-parse", "--show-toplevel").decode().strip()), ROOT)
        ignored = [".venv/Scripts/python.exe", "src/geo_eval/__pycache__/x.pyc",
                   "dist/test.whl", "private/input.txt", "research/record.md", "tests/evidence/x",
                   "tests/local.json", ".env", "runs/out.csv", "provenance/log", "build/tmp"]
        keep = ["tests/test_entry.py", "src/geo_eval/__init__.py",
                "src/geo_eval/contract/geo-eval-contract.schema.json", "README.md"]
        self.assertEqual(git("check-ignore", "--no-index", *ignored, *keep).decode().splitlines(), ignored)
        self.assertIn(b"text: unset", git("check-attr", "text", "--", keep[2]))

    def test_bilingual_instructions(self):
        en, zh = [(ROOT / name).read_text("utf-8") for name in ("README.md", "README.zh-CN.md")]
        self.assertEqual(en.split("```")[1], zh.split("```")[1])
        for text in (en, zh):
            for marker in ["qiujing-geo-eval", "0.1.0", "2.0.0", "D0.2", "D0.4",
                           "Apache-2.0", "CC BY 4.0", "CC0-1.0", "3.14.11"]:
                self.assertIn(marker, text)
