"""Independent pins for the offline candidate."""
import hashlib
import json
from pathlib import Path
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'examples/swatch'


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Release(unittest.TestCase):
    def test_plan(self):
        plan = json.loads((DEMO/'plan.json').read_bytes())
        raw = json.dumps(plan, sort_keys=True, separators=(',', ':')).encode('ascii')
        self.assertEqual(digest(raw), 'b7c6227e97396982272419f68822a21a68c2b92d018b2e9d0153567269d81716')
        self.assertEqual(digest(raw), (DEMO/'anchor.txt').read_text())
        self.assertNotEqual(digest(raw + b' '), digest(raw))
        self.assertEqual(len(plan['slots']), 2)

    def test_original(self):
        rows = [json.loads(line) for line in (DEMO/'runs.jsonl').read_bytes().splitlines()]
        self.assertEqual([r['status'] for r in rows], ['success', 'timeout'])
        answer = (DEMO/'answer.txt').read_bytes()
        self.assertEqual(answer, rows[0]['raw_text'].encode())
        self.assertEqual(digest(answer), '91de0d96e3426f974a80d3ddf60c37ef1045e7c649885b4f18a2be30b45e81f2')
        self.assertEqual(len(rows[0]['citations']), 2)

    def test_build(self):
        data = tomllib.loads((ROOT/'pyproject.toml').read_text('utf8'))
        self.assertEqual(data['build-system']['requires'], ['flit-core==4.2.0'])
        self.assertEqual(data['tool']['flit']['module']['name'], 'geo_eval')
        self.assertEqual(data['project']['scripts'], {'geo-eval': 'geo_eval.cli:main'})
        self.assertEqual(data['project']['requires-python'], '>=3.14.11,<3.15')
        self.assertNotIn('Programming Language :: Python :: 3.13', data['project']['classifiers'])
        self.assertNotIn('unreleased', data['project']['description'].lower())
        for lock in (ROOT/'locks').glob('*-cp*.lock'):
            rows = lock.read_text().splitlines()
            self.assertEqual(sorted(row.split()[0] for row in rows), sorted(data['project']['dependencies']))
            for row in rows:
                self.assertRegex(row, r' --hash=sha256:[a-f0-9]{64}$')

    def test_docs(self):
        texts = [(ROOT/name).read_text('utf8') for name in ('README.md', 'README.zh-CN.md')]
        for md in texts:
            for token in ('D32', 'D33', 'D34', '>=3.14.11,<3.15', '61.2995846', '62.4713777', '61.2712880',
                          'annotation-export', 'claim-matrix-import', 'reproduce', 'swatch'):
                self.assertIn(token, md)
        self.assertEqual(texts[0].split('~~~')[1::2], texts[1].split('~~~')[1::2])
