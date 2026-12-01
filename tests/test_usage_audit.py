import contextlib
import importlib.util
import io
import json
import re
import os
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/session-token-economy/scripts/usage_audit.py'
spec = importlib.util.spec_from_file_location('usage_audit', SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

NOW = time.time()


def stamp(offset_days=0.0):
    t = NOW - offset_days * 86400
    return time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(t))


def entry(mid, inp=10, cw=0, cr=0, out=5, model='m-big', days=0.0, session='s1', sidechain=False):
    return json.dumps(dict(type='assistant', timestamp=stamp(days), sessionId=session,
                           isSidechain=sidechain, message=dict(id=mid, model=model, usage=dict(
                               input_tokens=inp, cache_creation_input_tokens=cw,
                               cache_read_input_tokens=cr, output_tokens=out))))


class UsageAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, rel, lines):
        path = self.root / 'projects' / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return path

    def test_streamed_duplicates_count_once(self):
        self.write('proj/s1.jsonl', [entry('a', out=1), entry('a', out=9), entry('b')])
        rows = audit.collect([('x', str(self.root))], days=7, now=NOW)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(r['output'] for r in rows), [5, 9])

    def test_window_filters_old_calls_and_ignores_noise(self):
        self.write('proj/s1.jsonl', [entry('old', days=10), entry('new'), 'not json', '{"usage": 1}'])
        rows = audit.collect([('x', str(self.root))], days=7, now=NOW)
        self.assertEqual([r['input'] for r in rows], [10])

    def test_subagent_detection_by_path_and_flag(self):
        self.write('proj/s1.jsonl', [entry('m'), entry('flag', sidechain=True)])
        self.write('proj/s1/subagents/agent-1.jsonl', [entry('sub')])
        rows = audit.collect([('x', str(self.root))], days=7, now=NOW)
        self.assertEqual(sum(r['subagent'] for r in rows), 2)
        self.assertTrue(all(r['project'] == 'proj' for r in rows))

    def test_summary_shares_buckets_and_weights(self):
        self.write('heavy/s1.jsonl', [entry('h', cr=600_000, out=0)])
        self.write('light/s2.jsonl', [entry('l', inp=1000, out=0, session='s2')])
        rows = audit.collect([('x', str(self.root))], days=7, now=NOW)
        summary = audit.summarize(rows, dict(audit.DEFAULT_WEIGHTS), top=5)
        self.assertEqual(summary['by_project'][0]['key'], 'x/heavy')
        self.assertEqual({r['key'] for r in summary['by_context']}, {'>500k', '<50k'})
        self.assertAlmostEqual(sum(r['share'] for r in summary['by_project']), 1.0, places=3)
        self.assertEqual(summary['largest_context'], 600_010)

    def test_bucket_edges(self):
        self.assertEqual(audit.bucket(49_999), '<50k')
        self.assertEqual(audit.bucket(200_000), '200k-500k')
        self.assertEqual(audit.bucket(10_000_000), '>500k')

    def test_cli_json_and_empty_root(self):
        self.write('proj/s1.jsonl', [entry('a')])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            audit.main(['--root', f'x={self.root}', '--json', '--weights', '{"output": 1}'])
        data = json.loads(buf.getvalue())
        self.assertEqual(data['calls'], 1)
        self.assertEqual(data['weights']['output'], 1.0)
        empty = tempfile.mkdtemp(dir=self.temp.name)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            audit.main(['--root', f'e={empty}'])
        self.assertIn('calls: 0', buf.getvalue())

    def test_no_machine_paths_in_skill(self):
        skill = SCRIPT.parents[1]
        for path in skill.rglob('*'):
            if path.is_file() and path.suffix in {'.md', '.py'}:
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('/home/', text, path)
                self.assertIsNone(re.search(r'[\w.]+@[\w-]+\.\w+', text), path)


if __name__ == '__main__':
    unittest.main()
