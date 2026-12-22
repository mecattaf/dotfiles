"""Use the generated boot helper and keep list against a disposable home."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

SCRIPT, CONFIGURED_ROOT, *KEEP = shlex.split(os.environ['HOME_PRUNE_EXEC'])


def run(root, *keep, dry=False):
    env = dict(os.environ, HOME_PRUNE_DRY_RUN='1' if dry else '0')
    return subprocess.run([SCRIPT, str(root), *keep], env=env,
                          capture_output=True, text=True)


class HomePrune(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'tom'
        files = [
            '.ssh/id_ed25519', '.ssh/known_hosts', '.ssh/authorized_keys',
            '.local/share/keyrings/Default_Keyring.keyring',
            '.local/share/fish/fish_history', '.local/share/atuin/history.db',
            '.local/share/hf/extensions/x', '.local/share/tacit-fonts/a.ttf',
            '.local/state/fleet-deploy/marker', '.local/state/home-manager/gcroots/keep',
            '.local/state/nix/profiles/x',
            '.local/state/call-diarize/venv/bin/python', '.local/state/herdr/x',
            '.bash_history', '.terminfo/x/xterm-kitty',
            'compute/domicile/src/main.rs', '.wt/rawa/README.md', '.cache/nix/eval-cache',
            '.config/.wrangler/logs/a.log', '.config/gh/hosts.yml', 'Pictures/s.png',
            '.hidden-file', 'plain-file',
        ]
        for f in files:
            p = self.home / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f)
        (self.home / '.nix-profile').symlink_to(self.home / '.local/state/nix/profiles/x')
        outside = Path(self.temp.name) / 'outside'
        (outside / 'share').mkdir(parents=True)
        (outside / 'share/precious').write_text('outside')
        self.outside = outside

    def tree(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*')
                      if p.is_file() or p.is_symlink())

    def test_keeps_exactly_the_declared_paths(self):
        self.assertEqual(CONFIGURED_ROOT, '/persist/home/tom')
        result = run(self.home, *KEEP)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tree(), sorted([
            '.bash_history', '.local/share/atuin/history.db',
            '.local/share/fish/fish_history', '.local/share/keyrings/Default_Keyring.keyring',
            '.local/state/fleet-deploy/marker', '.local/state/home-manager/gcroots/keep',
            '.local/state/nix/profiles/x',
            '.nix-profile', '.ssh/authorized_keys', '.ssh/id_ed25519', '.ssh/known_hosts',
            '.terminfo/x/xterm-kitty',
        ]))

    def test_kept_parent_symlink_cannot_escape_the_fixture(self):
        (self.home / '.local').rename(self.home / 'old-local')
        (self.home / '.local').symlink_to(self.outside)
        result = run(self.home, *KEEP)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / '.local').is_symlink())
        self.assertEqual((self.outside / 'share/precious').read_text(), 'outside')

    def test_dry_run_changes_nothing(self):
        before = self.tree()
        result = run(self.home, *KEEP, dry=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('would remove compute', result.stdout)
        self.assertIn('would remove .local/state/call-diarize', result.stdout)
        self.assertNotIn('would remove .ssh', result.stdout)
        self.assertEqual(self.tree(), before)

    def test_refuses_an_empty_keep_list_and_bad_paths(self):
        self.assertEqual(run(self.home).returncode, 2)
        self.assertEqual(run(self.home, '/etc').returncode, 2)
        self.assertEqual(run(self.home, '.ssh/../compute').returncode, 2)
        self.assertEqual(run(self.home, '.ssh/').returncode, 2)
        self.assertTrue((self.home / 'compute').exists())

    def test_missing_root_is_a_no_op(self):
        result = run(Path(self.temp.name) / 'absent', *KEEP)
        self.assertEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
