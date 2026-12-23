"""Run the real CLI and hook commands using only a throwaway configuration."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent


class Cli(unittest.TestCase):
    def test_doctor_and_stats_outside_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / 'config with spaces'
            cli = config / 'bin/leash'
            fake = root / 'claude'
            fake.write_text('#!/bin/sh\necho "2.1.318 (Claude Code)"\n')
            fake.chmod(0o755)
            env = {**os.environ, 'HOME': tmp, 'CLAUDE_CONFIG_DIR': str(config),
                   'PATH': tmp + os.pathsep + os.environ['PATH']}

            def invoke(*args, status=0):
                result = subprocess.run(args, cwd=tmp, text=True, capture_output=True, env=env)
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                return result.stdout

            invoke(REPO / 'install.sh')
            self.assertIn('PostToolUse synthetic', invoke(cli, 'doctor'))
            self.assertFalse((config / 'leash/state').exists())
            (config / 'projects').mkdir()
            self.assertIn('0 requests', invoke(cli, 'stats'))
            self.assertEqual(invoke(cli, 'stats'), invoke(REPO / 'leash', 'stats'))
            (config / 'agents/scout.md').unlink()
            self.assertIn('FAIL  scout', invoke(cli, 'doctor', status=1))
            invoke(cli, 'stats', '--days', '0', status=2)
            invoke(cli, 'unknown', status=2)


if __name__ == '__main__':
    unittest.main()
