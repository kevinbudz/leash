import contextlib
import datetime as dt
import json
import io
import tempfile
import unittest
from pathlib import Path

from home.hooks.leash_stats import analyze, main


def record(model, usage, request='r1'):
    return {'type': 'assistant', 'requestId': request, 'message': {
        'id': 'm-' + request, 'model': model, 'usage': usage}}


class Stats(unittest.TestCase):
    def test_pricing_dedup_and_bad_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'session.jsonl'
            row = record('claude-haiku-5-5', {
                'input_tokens': 1_000_000, 'output_tokens': 1_000_000,
                'cache_creation_5m_input_tokens': 1_000_000,
                'cache_creation_1h_input_tokens': 1_000_000,
                'cache_read_input_tokens': 1_000_000})
            log.write_text(json.dumps(row) + '\n' + json.dumps(row) + '\n{oops\n')
            result = analyze([log])
            self.assertEqual(result['requests'], 1)
            self.assertEqual(result['malformed'], 1)
            self.assertAlmostEqual(result['haiku']['cost'], 4.675)
            self.assertEqual(result['haiku']['tokens']['input'], 1_000_000)

    def test_long_haiku_and_observed_opus_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'session.jsonl'
            rows = [record('claude-haiku-5-5', {'input_tokens': 100_001}, 'h'),
                    record('claude-haiku-5-5', {'input_tokens': 65_000}, 'h2'),
                    {'type':'system','subtype':'compact_boundary'},
                    record('claude-opus-5-6', {'input_tokens': 1_000_000}, 'o')]
            log.write_text('\n'.join(json.dumps(row) for row in rows))
            result = analyze([log])
            self.assertEqual(result['haiku']['long_requests'], 1)
            self.assertAlmostEqual(result['haiku']['cost'], .0565005)
            self.assertAlmostEqual(result['haiku']['premium'], .0400004)
            self.assertEqual(result['opus']['cost'], 4)
            self.assertEqual(result['haiku']['runs'], 1)
            self.assertEqual(result['compactions'], 1)
            self.assertEqual(result['haiku']['median_peak_input_tokens'], 100_001)

    def test_nested_cache_and_tool_result_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'session.jsonl'
            rows = [record('provider/claude-haiku-5-5-v1', {
                'cache_creation': {'ephemeral_5m_input_tokens': 10, 'ephemeral_1h_input_tokens': 20},
                'input_tokens': 64_970}, 'haiku'),
                {'type':'assistant','message':{'content':[{'type':'tool_use','id':'t','name':'Read'}]}},
                {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'t','content':'abc'}]}},
                record('claude-haiku-4-5', {'input_tokens': 100_001}, 'old')]
            log.write_text('\n'.join(json.dumps(x) for x in rows))
            result = analyze([log])
            self.assertEqual(result['haiku']['tokens']['cache_write_1h'], 20)
            self.assertEqual(result['haiku']['runs'], 1)
            self.assertEqual(result['threshold_replay']['reached_65k'], 1)
            self.assertEqual(result['tool_result_chars']['Read'], 3)
            self.assertEqual(result['unsupported'], 1)
            self.assertEqual(result['haiku']['runs_over_100k'], 0)
            self.assertEqual(result['threshold_replay']['reached_80k'], 0)

    def test_streamed_usage_and_exact_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'session.jsonl'
            rows = [record('claude-haiku-5-5', {
                'input_tokens': n, 'cache_creation_input_tokens': 100,
                'cache_read_input_tokens': 99_800, 'output_tokens': out}, str(n))
                    for n in (100, 101) for out in (10, 120, 60)]
            log.write_text('\n'.join(map(json.dumps, rows)))
            result = analyze([log])
            self.assertEqual(result['requests'], 2)
            h = result['haiku']
            self.assertEqual(h['long_requests'], 1)
            self.assertEqual(h['tokens']['output'], 240)
            self.assertAlmostEqual(h['long_spend'], (10.1 + 12.5 + 998 + 60) * 5e-6)
            self.assertAlmostEqual(h['cost'], h['short_cost'] + h['premium'])

    def test_filters_and_malformed_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = dt.datetime.now(dt.timezone.utc)
            rows = []
            for age in (0, 10):
                row = record('claude-haiku-5-5', {'input_tokens': 1000}, str(age))
                row['timestamp'] = (now - dt.timedelta(days=age)).isoformat()
                rows.append(row)
            rows.extend([None, {'timestamp': 'invalid'}, {'timestamp': now.isoformat(),
                         **record('claude-haiku-5-5', {'input_tokens': 'bad'})}])
            folder = Path(tmp) / 'subagents'
            folder.mkdir()
            (folder / 'agent-T.jsonl').write_text('\n'.join(map(json.dumps, rows)))
            parent = record('claude-opus-5-6', {'input_tokens': 1_000_000}, 'opus')
            parent['timestamp'] = now.isoformat()
            (Path(tmp) / 'parent.jsonl').write_text(json.dumps(parent))
            result = analyze([tmp], days=1, subagents=True)
            self.assertEqual(result['requests'], 1)
            self.assertEqual(result['files'], 1)
            self.assertEqual(result['malformed'], 3)
            self.assertEqual(analyze([tmp])['requests'], 3)

    def test_main_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'empty.jsonl'
            log.write_text('')
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(main([str(log), '--json']), 0)
            self.assertEqual(json.loads(stdout.getvalue())['haiku']['runs'], 0)


if __name__ == '__main__':
    unittest.main()
