"""Installer behavior against isolated synthetic repository/config directories."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.home = self.repo / 'home'
        self.target = self.root / 'config'
        self.repo.mkdir()
        (self.repo / 'install.sh').write_bytes((REPO / 'install.sh').read_bytes())
        for rel in ('agents/engineer.md', 'agents/scout.md', 'agents/verifier.md',
                    'hooks/guard_git.py', 'hooks/headroom.py', 'hooks/leash_stats.py',
                    'bin/leash', 'agents/extra.md', 'CLAUDE.md',
                    'settings.json', 'hooks/stray.py'):
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(rel + '\n')

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, *args):
        return subprocess.run(['bash', str(self.repo / 'install.sh'), *args],
                              text=True, capture_output=True,
                              env={**os.environ, 'CLAUDE_CONFIG_DIR': str(self.target)})

    def test_default_installs_only_minimal_files_and_is_idempotent(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {'agents/engineer.md', 'agents/scout.md', 'agents/verifier.md',
                    'hooks/guard_git.py', 'hooks/headroom.py', 'hooks/leash_stats.py', 'bin/leash'}
        actual = {str(p.relative_to(self.target)) for p in self.target.rglob('*') if p.is_file()}
        self.assertEqual(actual, expected)
        second = self.run_install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn('unchanged 7', second.stdout)
        self.assertFalse((self.target / 'backups').exists())

    def test_dry_run_does_not_write(self):
        result = self.run_install('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.target.exists())

    def test_full_keeps_legacy_files_and_installs_cli_and_stats(self):
        result = self.run_install('--full')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.target / 'hooks/stray.py').exists())
        for rel in ('CLAUDE.md', 'settings.json', 'agents/extra.md',
                    'hooks/leash_stats.py', 'bin/leash'):
            self.assertTrue((self.target / rel).is_file(), rel)

    def test_updated_file_is_backed_up(self):
        self.target.mkdir(parents=True)
        p = self.target / 'agents/engineer.md'
        p.parent.mkdir()
        p.write_text('user version\n')
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = list((self.target / 'backups').glob('*/agents/engineer.md'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), 'user version\n')


if __name__ == '__main__':
    unittest.main()
