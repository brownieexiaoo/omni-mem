"""Offline CLI regressions: all Git state, hooks, logs and remotes are disposable."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
GUARD = SCRIPTS / 'secret-guard.py'
ZERO = '0' * 40


def github_token():
    return 'ghp_' + 'Ab92cD' * 6


class RepositoryCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / 'machine A'
        self.remote = self.root / 'upstream.git'
        # Do not inherit Git's index, worktree, global hooks, URL rewrites or credentials.
        self.env = {
            'PATH': os.environ['PATH'],
            'HOME': str(self.root),
            'TMPDIR': str(self.root),
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_ALLOW_PROTOCOL': 'file',
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_EDITOR': 'true',
            'GIT_AUTHOR_NAME': 'Test User',
            'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_NAME': 'Test User',
            'GIT_COMMITTER_EMAIL': 'test@example.invalid',
            'PYTHONDONTWRITEBYTECODE': '1',
        }
        self.git(self.root, 'init', '-b', 'main', self.repo)
        self.git(self.root, 'init', '--bare', '-b', 'main', self.remote)
        self.git(self.repo, 'remote', 'add', 'origin', self.remote)

    def command(self, cwd, *args, expected=0, stdin='', sensitive=()):
        result = subprocess.run(args, cwd=cwd, env=self.env, input=stdin,
                                capture_output=True, text=True, timeout=20)
        for value in sensitive:
            if value in result.stdout or value in result.stderr:
                self.fail('Command exposed a synthetic secret in its output')
        self.assertEqual(result.returncode, expected,
                         f'{args!r}\n{result.stdout}\n{result.stderr}')
        return result.stdout.strip()

    def git(self, repo, *args, **kwargs):
        return self.command(repo, 'git', *args, **kwargs)

    def commit(self, repo, message):
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-m', message)
        return self.git(repo, 'rev-parse', 'HEAD')

    def install_hooks(self):
        hooks = self.repo / '.githooks'
        hooks.mkdir()
        for name in ('pre-commit', 'pre-push'):
            shutil.copy2(SCRIPTS.parent / '.githooks' / name, hooks / name)
        (self.repo / 'scripts').mkdir()
        shutil.copy2(GUARD, self.repo / 'scripts')
        self.git(self.repo, 'config', 'core.hooksPath', '.githooks')


class GuardTests(RepositoryCase):
    def guard(self, *args, **kwargs):
        return self.command(self.repo, sys.executable, GUARD, '--repo', self.repo,
                            *args, **kwargs)

    def test_documentation_and_json(self):
        (self.repo / 'guide.md').write_text(
            'SEC-01: never commit .env or .env.local.\n'
            'Example: `API_KEY=<your-token>` (placeholder only).\n')
        report = json.loads(self.guard('--json', '--worktree'))
        self.assertTrue(report['ok'])
        self.assertEqual(report['findings'], [])
        self.git(self.repo, 'add', 'guide.md')
        self.guard('--staged')

    def test_guard_and_test_source_are_clean(self):
        paths = []
        for source in (GUARD, Path(__file__).resolve()):
            relative = source.relative_to(SCRIPTS.parent)
            target = self.repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            paths.append(relative)
        self.guard('--files', *paths)

    def test_forbidden_names_even_with_harmless_content(self):
        for name in (
            '.env', '.env.local', 'auth.json', 'credentials.yaml',
            'cert.pem', 'id_ed25519', 'credentials.json',
        ):
            with self.subTest(name=name):
                path = self.repo / name
                path.touch()
                self.guard('--files', name, expected=1)
                path.unlink()

    def test_utf16_and_secret_filename_detection(self):
        token = github_token()
        utf16_note = self.repo / 'utf16.md'
        utf16_note.write_bytes(token.encode('utf-16'))
        self.guard('--worktree', expected=1, sensitive=(token,))
        utf16_note.unlink()
        secret_name = self.repo / f'{token}.txt'
        secret_name.touch()
        report = json.loads(self.guard('--json', '--worktree', expected=1, sensitive=(token,)))
        self.assertFalse(report['ok'])
        self.assertEqual(report['findings'][0]['path'], '[redacted]')
        secret_name.unlink()

    def test_first_push_to_new_remote_ignores_unrelated_remote(self):
        self.install_hooks()
        other_remote = self.root / 'backup.git'
        self.git(self.root, 'init', '--bare', '-b', 'main', other_remote)
        self.git(self.repo, 'remote', 'add', 'backup', other_remote)
        note = self.repo / 'note.md'
        note.write_text(github_token())
        self.git(self.repo, 'add', 'note.md')
        self.git(self.repo, 'commit', '--no-verify', '-m', 'secret commit')
        self.git(self.repo, 'push', '--no-verify', 'backup', 'main')
        self.git(self.repo, 'push', 'origin', 'main', expected=1, sensitive=(github_token(),))

    def test_symlinks_in_worktree_and_index(self):
        (self.root / 'outside.md').write_text('ordinary text\n')
        link = self.repo / 'link.md'
        for target in ('../outside.md', '.env'):
            with self.subTest(target=target):
                link.symlink_to(target)
                self.guard('--worktree', expected=1)
                self.git(self.repo, 'add', 'link.md')
                link.unlink()
                self.guard('--staged', expected=1)
                self.git(self.repo, 'rm', '--cached', '-f', 'link.md')

    def test_worktree_rejects_hardlink_until_extra_link_is_removed(self):
        note = self.repo / 'note.md'
        note.write_text('ordinary text\n')
        alias = self.root / 'copy.md'
        os.link(note, alias)
        report = json.loads(self.guard('--json', '--worktree', expected=1))
        self.assertEqual([(f['path'], f['rule_id']) for f in report['findings']],
                         [('note.md', 'unsafe_hardlink')])
        alias.unlink()
        self.guard('--worktree')

    def test_size_limit(self):
        (self.repo / 'large.md').write_bytes(b'x' * 2048)
        self.guard('--max-bytes', '1024', '--worktree', expected=1)
        self.guard('--max-bytes', '4096', '--worktree')

    def test_secret_types_and_redaction(self):
        password = 'Db9' + 'z7Aq' * 5
        fixtures = {
            'pem': ('-----BEGIN ' + 'PRIVATE KEY-----', ''),
            'github': (github_token(), ''),
            'aws': ('AKIA' + '1234567890ABCDEF', ''),
            'openai': ('sk-proj-' + 'Ab12' * 12, ''),
            'postgres': ('postgresql://' + 'alice:' + password + '@localhost/db', ''),
            'assignment': ('B7q2W9mZ' + 'p4Ky6Rc5' + 'N8fxT3aL' + 'v0JsEd1H', 'API_KEY='),
        }
        for kind, (value, prefix) in fixtures.items():
            with self.subTest(kind=kind):
                (self.repo / 'note.md').write_text(prefix + value + '\n')
                sensitive = (value, password)
                self.guard('--worktree', expected=1, sensitive=sensitive)
                output = self.guard('--json', '--files', 'note.md', expected=1,
                                    sensitive=sensitive)
                report = json.loads(output)
                self.assertFalse(report['ok'])
                self.assertEqual(report['findings'][0]['path'], 'note.md')

    def test_prefixed_assignments_short_passwords_and_http_credentials(self):
        key = 'Ab92' * 5
        short = 'q' + '7'
        userinfo = 'user:' + 'pass'
        cases = [
            ('AWS_SECRET_ACCESS_KEY', key, 'generic_secret_assignment'),
            ('DB_PASSWORD', short, 'password_assignment'),
            ('APP_API_KEY', 'example-token-' + key, 'generic_secret_assignment'),
            ('MY_SECRET_TOKEN', key + '-placeholder', 'generic_secret_assignment'),
            ('password', 'changeme' + short, 'password_assignment'),
            ('pwd', short, 'password_assignment'),
        ]
        lines = [f'{name}={value}' for name, value, _ in cases]
        lines.extend(f'{scheme}://{userinfo}@host' for scheme in ('http', 'https'))
        (self.repo / 'note.md').write_text('\n'.join(lines))
        report = json.loads(self.guard('--json', '--worktree', expected=1,
                                       sensitive=(key, short, userinfo)))
        rules = [rule for _, _, rule in cases] + ['http_with_password'] * 2
        self.assertCountEqual([(f['line'], f['rule_id']) for f in report['findings']],
                              enumerate(rules, start=1))

    def test_documented_placeholders_and_plain_urls_are_allowed(self):
        examples = {
            'AWS_SECRET_ACCESS_KEY': '${AWS_SECRET_ACCESS_KEY}',
            'DB_PASSWORD': 'changeme',
            'APP_API_KEY': 'your-api-key-here',
            'MY_SECRET_TOKEN': '{{ vault.token }}',
            'password': '<your-password>',
        }
        lines = [f'`{name}="{value}"`' for name, value in examples.items()]
        lines.extend(['See https://example.invalid/docs for password guidance.',
                      'http://localhost:8080/', 'https://user:' + 'redacted' + '@host'])
        (self.repo / 'guide.md').write_text('\n'.join(lines))
        self.guard('--worktree')

    def test_force_staged_local_artifacts_and_public_examples(self):
        blocked = ('telemetry/events-2026-12.jsonl', 'dashboard/index.html',
                   'dashboard/snapshot.json', 'bootstrap-manifest.json')
        allowed = ('demo/vault/telemetry/events-2026-12.jsonl', 'dashboard/demo.html',
                   'dashboard/template.html')
        (self.repo / '.gitignore').write_text(''.join(f'/{name}\n' for name in blocked))
        for name in allowed:
            target = self.repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SCRIPTS.parent / name, target)
        self.git(self.repo, 'add', '--', *allowed)
        self.guard('--staged')
        for name in blocked:
            target = self.repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('{}\n')
        self.git(self.repo, 'add', '-f', '--', *blocked)
        report = json.loads(self.guard('--json', '--staged', expected=1))
        self.assertCountEqual([(f['path'], f['rule_id']) for f in report['findings']],
                              [(name, 'local_artifact') for name in blocked])

    def test_renamed_dashboard_exports_distinguish_local_from_demo(self):
        for label in ('demo', 'local'):
            snapshot = {'schema_version': 'omni-mem-snapshot/v1',
                        'meta': {'source_label': label}}
            payload = json.dumps({'snapshots': {label: snapshot}}, separators=(',', ':'))
            (self.repo / 'report.json').write_text(json.dumps(snapshot, indent=2))
            (self.repo / 'report.html').write_text(
                f'<script id="omni-mem-data" type="application/json">{payload}</script>')
            self.git(self.repo, 'add', 'report.json', 'report.html')
            if label == 'demo':
                self.guard('--staged')
            else:
                report = json.loads(self.guard('--json', '--staged', expected=1))
                self.assertCountEqual([(f['path'], f['rule_id']) for f in report['findings']],
                                      [('report.html', 'local_artifact'),
                                       ('report.json', 'local_artifact')])

    def test_staged_snapshot_is_independent_of_worktree(self):
        note = self.repo / 'note.md'
        note.write_text(github_token())
        self.git(self.repo, 'add', 'note.md')
        note.write_text('clean\n')
        self.guard('--staged', expected=1, sensitive=(github_token(),))
        self.git(self.repo, 'add', 'note.md')
        note.write_text(github_token())
        self.guard('--staged')

    def test_history_ranges_and_pre_push_protocol(self):
        note = self.repo / 'note.md'
        note.write_text('base\n')
        base = self.commit(self.repo, 'base')
        self.guard('--all-history')
        note.write_text(github_token())
        bad = self.commit(self.repo, 'unsafe snapshot')
        note.write_text('fixed\n')
        tip = self.commit(self.repo, 'remove unsafe content')
        self.guard('--worktree')
        self.guard('--all-history', expected=1, sensitive=(github_token(),))
        self.guard('--commits', f'{base}..{tip}', expected=1, sensitive=(github_token(),))
        self.guard('--commits', f'{bad}..{tip}')
        for case, local, remote, code in (
            ('initial', tip, ZERO, 1), ('update', bad, base, 1),
            ('clean update', tip, bad, 0), ('delete', ZERO, tip, 0),
        ):
            with self.subTest(case=case):
                ref = '(delete)' if local == ZERO else 'refs/heads/main'
                line = f'{ref} {local} refs/heads/main {remote}\n'
                self.guard('--pre-push', stdin=line, expected=code, sensitive=(github_token(),))

    def test_invalid_revision_is_an_error(self):
        self.guard('--commits', 'missing-base..missing-tip', expected=2)

    def test_git_hooks_reject_staged_and_outgoing_secrets(self):
        self.install_hooks()
        note = self.repo / 'note.md'
        note.write_text('clean\n')
        base = self.commit(self.repo, 'clean')
        self.git(self.repo, 'push', 'origin', 'main')
        note.write_text(github_token())
        self.git(self.repo, 'add', 'note.md')
        self.git(self.repo, 'commit', '-m', 'unsafe', expected=1, sensitive=(github_token(),))
        self.assertEqual(self.git(self.repo, 'rev-parse', 'HEAD'), base)
        # Simulate a commit imported from a machine without the commit hook.
        self.git(self.repo, 'commit', '--no-verify', '-m', 'imported')
        self.git(self.repo, 'push', 'origin', 'main', expected=1, sensitive=(github_token(),))
        self.assertEqual(self.git(self.remote, 'rev-parse', 'HEAD'), base)

    def test_commit_msg_mode_reads_stdin_and_redacts(self):
        self.guard('--commit-msg', stdin='Add notes on hooks\n')
        token = github_token()
        message = f'Document setup\n\nSee {token}\n'
        self.guard('--commit-msg', stdin=message, expected=1, sensitive=(token,))
        report = json.loads(self.guard('--commit-msg', '--json', stdin=message,
                                       expected=1, sensitive=(token,)))
        self.assertFalse(report['ok'])
        self.assertEqual(
            [(f['path'], f['line'], f['rule_id']) for f in report['findings']],
            [('[commit message]', 3, 'github_token')])

    def test_external_hooks_path_for_markdown_vault_repo(self):
        vault = self.root / 'omni-mem-vault'
        self.git(self.root, 'init', '-b', 'main', vault)
        self.git(vault, 'remote', 'add', 'origin', self.remote)
        self.git(vault, 'config', 'core.hooksPath', str(SCRIPTS.parent / '.githooks'))
        self.assertFalse((vault / 'scripts').exists())
        index = vault / 'index.md'
        index.write_text('# Vault\n\n- [[note]]\n')
        token = github_token()
        leaked = vault / 'leaked.md'
        leaked.write_text(token)
        self.git(vault, 'add', 'leaked.md')
        self.git(vault, 'commit', '-m', 'Add leaked note', expected=1, sensitive=(token,))
        self.git(vault, 'rm', '--cached', 'leaked.md')
        leaked.unlink()
        self.git(vault, 'add', 'index.md')
        self.git(vault, 'commit', '-m', 'Add vault index')
        base = self.git(vault, 'rev-parse', 'HEAD')
        self.git(vault, 'push', '-u', 'origin', 'main')
        self.assertEqual(self.git(self.remote, 'rev-parse', 'refs/heads/main'), base)
        note = vault / 'note.md'
        note.write_text('# Note\n')
        self.git(vault, 'add', 'note.md')
        self.git(vault, 'commit', '-m', f'See {token}', expected=1, sensitive=(token,))
        self.assertEqual(self.git(vault, 'rev-parse', 'HEAD'), base)
        self.git(vault, 'commit', '-m', 'Add note')
        self.git(vault, 'push', 'origin', 'main')
        imported = vault / 'imported.md'
        imported.write_text(token)
        self.git(vault, 'add', 'imported.md')
        self.git(vault, 'commit', '--no-verify', '-m', 'imported')
        tip = self.git(vault, 'rev-parse', 'HEAD')
        self.git(vault, 'push', 'origin', 'main', expected=1, sensitive=(token,))
        remote = self.git(self.remote, 'rev-parse', 'refs/heads/main')
        self.assertEqual(remote, self.git(vault, 'rev-parse', 'HEAD~1'))
        self.assertNotEqual(remote, tip)

    def test_large_file_allowlist_for_promo_video(self):
        docs = self.repo / 'docs'
        docs.mkdir()
        (docs / 'omni-mem-promo.mp4').write_bytes(b'\x00' * 2048)
        self.guard('--max-bytes', '1024', '--worktree')
        (docs / 'oversized.md').write_bytes(b'x' * 2048)
        report = json.loads(self.guard('--json', '--max-bytes', '1024',
                                       '--worktree', expected=1))
        self.assertEqual([(f['path'], f['rule_id']) for f in report['findings']],
                         [('docs/oversized.md', 'large_file')])


if __name__ == '__main__':
    unittest.main()
