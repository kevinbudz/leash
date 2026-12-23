"""Scripted checks for the hooks in home/hooks."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent / 'home' / 'hooks'

BLOCKED = [
    'git reset --hard', 'git stash', 'git stash pop', 'cd x && git -C /r commit -m "a b"',
    'git checkout -- a.rs', 'git restore .', 'git clean -fd', '/usr/bin/git switch main',
    'bash -c "git reset"', 'bash -lc "cd x; git stash"', 'echo "$(git stash)"',
    'git status\ngit commit -am x', '(git reset)', 'X=1 git -c a=b commit', 'true;git stash',
    "cat <<E\ndon't\nE\ngit reset --hard", 'eval "git reset"', 'git add a && git commit',
]
ALLOWED = [
    'git status', 'git diff HEAD', 'git log --grep=reset', 'git stash list',
    'git stash show -p', 'git clean -nd', 'grep -rn "git reset" .', 'echo "git commit"',
    'git show HEAD:commit', 'cargo test 2>&1 | tail', 'git blame reset.rs',
    'git diff -- commit', 'ls .git', '',
]
# (context in K tokens, text expected in the note; None means silent), in order.
CONTEXT = [
    (60, None), (66, 'Stop exploring'), (68, None), (79, 'Stop exploring'), (81, 'Time to finish'),
    (84, None), (99, 'Time to finish'), (101, 'past the 100K'),
    (25, None), (66, 'Stop exploring'), (112, 'past the 100K'),  # after compaction
]


def run(hook, payload, **env):
    return subprocess.run([sys.executable, str(HOOKS / hook)], input=json.dumps(payload),
                          text=True, capture_output=True, env={**os.environ, **env})


class GuardGit(unittest.TestCase):
    def check(self, commands, code):
        for command in commands:
            with self.subTest(command=command):
                result = run('guard_git.py', {'tool_input': {'command': command}})
                self.assertEqual(result.returncode, code, result.stderr)

    def test_blocks(self):
        self.check(BLOCKED, 2)

    def test_allows(self):
        self.check(ALLOWED, 0)


class Headroom(unittest.TestCase):
    def test_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'subagents' / 'agent-T.jsonl'
            log.parent.mkdir()
            for used, expected in CONTEXT:
                with self.subTest(used=used):
                    log.write_text(json.dumps({'type': 'assistant', 'message': {
                        'usage': {'input_tokens': used * 1000}}}) + '\n')
                    out = run('headroom.py', {'agent_id': 'T', 'transcript_path': str(log)},
                              CLAUDE_CONFIG_DIR=tmp).stdout
                    if expected is None:
                        self.assertEqual(out, '')
                    else:
                        self.assertIn(expected, out)

    def test_every_haiku_agent_has_the_hook(self):
        for agent in sorted((HOOKS.parent / 'agents').glob('*.md')):
            with self.subTest(agent=agent.name):
                frontmatter = agent.read_text().split('---')[1]
                if 'model: haiku' not in frontmatter:
                    continue
                self.assertIn('PostToolUse:', frontmatter)
                self.assertIn('PreToolUse:', frontmatter)
                self.assertEqual(frontmatter.count('hooks/headroom.py'), 2)
                self.assertIn('autoCompactWindow: 128000', frontmatter)

    def test_agents_compact_before_100k(self):
        # A 128K window compacted at ~95K; a larger one lets agents pass 100K first.
        settings = json.loads((HOOKS.parent / 'settings.json').read_text())
        self.assertLessEqual(settings['modelSettings']['claude-haiku-5-5']['autoCompactWindow'], 128_000)
        for agent in sorted((HOOKS.parent / 'agents').glob('*.md')):
            for line in agent.read_text().split('---')[1].splitlines():
                if line.startswith('autoCompactWindow:'):
                    with self.subTest(agent=agent.name):
                        self.assertLessEqual(int(line.split(':')[1]), 128_000)

    def test_ignores_main_session(self):
        self.assertEqual(run('headroom.py', {'transcript_path': '/none'}).stdout, '')


class Budget(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / 'session/subagents/agent-X.jsonl'
        self.log.parent.mkdir(parents=True)

    def append(self, row):
        with self.log.open('a') as f:
            print(json.dumps(row), file=f)

    def usage(self, count):
        self.append({'type': 'assistant', 'message': {'usage': {
            'input_tokens': 500, 'cache_read_input_tokens': count - 1500,
            'cache_creation_input_tokens': 1000, 'output_tokens': 1000}}})

    def invoke(self, **fields):
        payload = dict(agent_id='X', transcript_path=str(self.root / 'session.jsonl'))
        result = run('headroom.py', {**payload, **fields}, CLAUDE_CONFIG_DIR=str(self.root))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, '')
        return json.loads(result.stdout)['hookSpecificOutput'] if result.stdout else {}

    def test_large_result_and_incomplete_record(self):
        self.usage(92000)
        self.append({'type': 'user', 'message': {'content': 'x' * 550000}})
        with self.log.open('a') as f:
            f.write('{"type":"assistant","message":{"usage":')
        self.assertIn('92K', self.invoke()['additionalContext'])

    def test_compaction_above_warning_floor(self):
        self.usage(99000)
        self.assertIn('Time to finish', self.invoke()['additionalContext'])
        self.append({'type': 'system', 'subtype': 'compact_boundary'})
        self.assertFalse(self.invoke())
        self.usage(71000)
        self.assertIn('Stop exploring', self.invoke()['additionalContext'])
        self.assertFalse(self.invoke())
        self.usage(81000)
        self.assertIn('Time to finish', self.invoke()['additionalContext'])

    def test_inclusive_short_price(self):
        self.usage(100000)
        self.assertNotIn('past the 100K', self.invoke()['additionalContext'])
        self.usage(100001)
        self.assertIn('past the 100K', self.invoke()['additionalContext'])

    def test_concurrent_deduplication(self):
        for n in (76000, 78000, 80000, 82000):
            self.usage(n)
        with ThreadPoolExecutor(max_workers=6) as pool:
            notes = [v['additionalContext'] for v in pool.map(lambda _: self.invoke(), range(6)) if v]
        self.assertEqual(len(notes), 1)
        self.assertIn('Time to finish', notes[0])

    def test_notes_push_unwritten_work_to_completion(self):
        self.usage(66000)
        self.assertIn('not a reason to stop', self.invoke()['additionalContext'])
        for count in (82000, 96000, 105000):
            with self.subTest(count=count):
                self.usage(count)
                note = self.invoke()['additionalContext']
                self.assertIn('written none, write them now', note)
                self.assertNotIn('turns to', note)

    def test_limits_preserve_other_arguments_and_permissions(self):
        def pre(tool, **args):
            return self.invoke(hook_event_name='PreToolUse', tool_name=tool, tool_input=args)
        self.usage(74000)
        self.assertFalse(pre('Read', file_path='a'))
        self.usage(75000)
        result = pre('Read', file_path='a', offset=300)
        self.assertEqual(result['updatedInput'], {'file_path': 'a', 'offset': 300, 'limit': 400})
        self.assertNotIn('permissionDecision', result)
        self.assertFalse(pre('Read', file_path='a', limit=2))
        self.assertFalse(pre('Read', file_path='a.PDF'))
        self.assertFalse(pre('Read', file_path='a.png'))
        self.assertFalse(pre('Edit', file_path='a'))
        self.usage(86000)
        self.assertEqual(pre('Grep', pattern='x', head_limit=0)['updatedInput'],
                         {'pattern': 'x', 'head_limit': 40})
        self.usage(96000)
        self.assertEqual(pre('Read', file_path='a', limit=1000)['updatedInput']['limit'], 60)

    def test_bash_log_roundtrip_and_fail_open(self):
        self.usage(88000)
        text = 'start\n' + 'é' * 30000 + 'end'
        result = dict(stdout=text, stderr='warning', interrupted=False, isImage=False)
        def post(**extra):
            return self.invoke(tool_name='Bash', tool_response=result, **extra)
        self.assertNotIn('updatedToolOutput', post())
        directory = self.root / 'scratch dir'
        replacement = post(scratchpad_dir=str(directory))['updatedToolOutput']
        self.assertTrue(replacement['stdout'].startswith('start'))
        self.assertTrue(replacement['stdout'].endswith('end'))
        self.assertEqual(replacement['stderr'], 'warning')
        self.assertLessEqual(len(replacement['stdout']) + len(replacement['stderr']), 4000)
        saved, = directory.glob('*.stdout')
        self.assertIn(str(saved), replacement['stdout'])
        self.assertEqual(saved.read_text(), text)
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('updatedToolOutput', post(scratchpad_dir=str(self.log)))
        result['isImage'] = True
        self.assertNotIn('updatedToolOutput', post(scratchpad_dir=str(directory)))


if __name__ == '__main__':
    unittest.main()
