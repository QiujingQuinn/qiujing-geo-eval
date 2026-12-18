"""Offline checks. Run with python -IB ci/test_bootstrap.py outside product discovery."""
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
CI = runpy.run_path(str(HERE/'qualify.py'))
ROOT = HERE.parent
PINS = json.loads((HERE/'bootstrap.json').read_bytes())


class Bootstrap(unittest.TestCase):
    def test_interpreter(self):
        CI['check_runtime']((3, 14, 11), False)
        for version, disabled in [((3, 14, 10), False), ((3, 14, 11), True)]:
            with self.assertRaises(RuntimeError):
                CI['check_runtime'](version, disabled)

    def test_pins(self):
        self.assertEqual(len(PINS), 10)
        for target in ('win', 'linux'):
            files = [v for n, v in PINS.items()
                     if n.endswith('.whl') and v['target'] in ('all', target)]
            locks = ['pip.lock', 'build.lock', target+'-cp314.lock']
            expected = [line.split('sha256:')[1] for f in locks
                        for line in (ROOT/'locks'/f).read_text().splitlines()]
            self.assertEqual(len(files), 7)
            self.assertCountEqual([x['sha256'] for x in files], expected)
        self.assertEqual({v['sha256'] for k, v in PINS.items() if not k.endswith('.whl')}, {
            '7a0c1fdb6450f8924c5dbfda7991f8e551b9fbd68923765e00896a2692d1814a',
            'ded22299dc644bb22b77e27ab224515d19b8488b8bae5693b1504c1fe0926636'})
        self.assertEqual({s.split()[0] for s in (HERE/'SHA256.txt').read_text().splitlines()}, {
            'b419304e330cd42512dc62fe5053dc6796394eac5bc888b76aa181de9c8a9896',
            'd35bd1a55c61e556daf6403070e2f986a42d5f92f02217cad14d66bd59ae6133'})

    def test_before_venv(self):
        spawn = Mock(side_effect=AssertionError('premature command'))
        with tempfile.TemporaryDirectory() as folder, patch.dict(
                CI['prepare'].__globals__, command=spawn, offline_pip=spawn):
            tmp = Path(folder).resolve()
            src = tmp/'inputs'
            src.mkdir()
            names = [n for n, pin in PINS.items()
                     if n.endswith('.whl') and pin['target'] in ('all', CI['PLATFORM'])]
            for n in names[:-1]:
                (src/n).write_bytes(bytes(PINS[n]['size']))
            with self.assertRaises(AssertionError):
                CI['prepare'](tmp, src)
            (src/names[-1]).touch()
            (src/'unexpected.whl').touch()
            with self.assertRaises(AssertionError):
                CI['prepare'](tmp, src)
            (src/'unexpected.whl').unlink()
            (src/names[-1]).write_bytes(bytes(PINS[names[-1]]['size']))
            with self.assertRaisesRegex(ValueError, 'Unapproved wheel'):
                CI['prepare'](tmp, src)
            spawn.assert_not_called()

    def test_archive_paths(self):
        for path in ('../escape', 'dir/../../escape', 'C:/item', '/item', 'a\\b'):
            with self.assertRaises(AssertionError):
                CI['check']([path], 'wheel')

    def test_workflow(self):
        yml = (ROOT/'.github/workflows/qualification.yml').read_text()
        for value in ('workflow_dispatch:', 'reviewed_sha:', 'contents: read',
                      'windows-amd64-31411', 'linux-x64-31411', 'windows-2025', 'ubuntu-24.04',
                      'persist-credentials: false', 'timeout-minutes: 45', './ci/bootstrap.ps1'):
            self.assertIn(value, yml)
        self.assertEqual([s.split('uses: ')[1] for s in yml.splitlines() if 'uses: ' in s],
                         ['actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09'])
        script = (HERE/'bootstrap.ps1').read_text()
        self.assertNotIn('--upgrade', script)
        self.assertEqual([s.strip() for s in script.splitlines() if 'setup.' in s], [
            "if ($zip.Entries.Count -ne 2 -or !$zip.GetEntry($name) -or !$zip.GetEntry('setup.ps1')) {",
            "if ($Destination -and $name -cne './setup.sh') {"])
        code = (HERE/'qualify.py').read_text()
        for term in ('urllib', 'download', '--upgrade', 'https:'):
            self.assertNotIn(term, code)
        for term in ('--without-pip', '--no-index', '--require-hashes', '--only-binary=:all:',
                     'match_artifacts(store)', 'bulk_links.py', 'ci/regression.py'):
            self.assertIn(term, code)


if __name__ == '__main__':
    if not sys.flags.isolated or sys.flags.optimize:
        raise RuntimeError('Isolated interpreter without optimization required')
    unittest.main(verbosity=2)
