"""Dashboard publication boundaries and the data contract of the bundled renderer."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import operator
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_dashboard as dashboard
sys.path.pop(0)


SENTINEL = 'private-vault-marker-8297'
MODES = ((), ('--demo-only',))


def unpack(html):
    data, script = html.split('<script id="omni-mem-data" type="application/json">', 1)[1].split('</script>', 1)
    return json.loads(data), script


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.default = self.base / '.omni-mem'
        self.local = self.base / 'configured'
        self.other = self.base / 'explicit'
        for root in (self.local, self.default, self.other):
            root.mkdir()
            (root / 'profile.md').write_text(f'- **PREF-01** {SENTINEL}', encoding='utf-8')
            (root / 'inbox.md').write_text(SENTINEL, encoding='utf-8')
        env = patch.dict(os.environ, HOME=str(self.base), OMNI_MEM_DIR=str(self.local))
        env.start()
        self.addCleanup(env.stop)
        self.html = self.base / 'bundle.html'
        self.snapshot = self.base / 'snapshot.json'
        self.log = io.StringIO()

    def build(self, *args, html=None, snapshot=None):
        with redirect_stdout(self.log), redirect_stderr(self.log):
            return dashboard.main([*args, '-o', str(html or self.html),
                                   '--json-out', str(snapshot or self.snapshot)])

    def reject_demo(self, root):
        # Fail at the snapshot boundary, before even a redacted read could occur.
        with patch.object(dashboard, 'build_snapshot', side_effect=AssertionError('read local data')):
            with self.assertRaises(ValueError) as error:
                self.build('--demo-only', '--demo-root', str(root))
        self.assertNotIn(SENTINEL, str(error.exception) + self.log.getvalue())
        self.assertFalse(self.html.exists())
        self.assertFalse(self.snapshot.exists())

    def test_local_and_aliased_demo_roots_rejected_before_snapshot(self):
        alias = self.base / 'alias'
        alias.symlink_to(self.local, target_is_directory=True)
        for root in (self.default, self.local, alias):
            with self.subTest(root=root):
                self.reject_demo(root)
        # Exercise overlap independently of the bundled-path allowlist.
        with patch.object(dashboard, 'DEFAULT_DEMO_ROOT', self.local):
            self.reject_demo(self.local)

    def test_bundled_path_cannot_hide_links_to_local_inputs(self):
        demo = self.base / 'demo' / 'vault'
        demo.parent.mkdir()
        with patch.object(dashboard, 'DEFAULT_DEMO_ROOT', demo):
            demo.symlink_to(self.local, target_is_directory=True)
            self.reject_demo(demo)
            demo.unlink()
            demo.mkdir()
            nested = demo / 'playbooks'
            nested.symlink_to(self.local, target_is_directory=True)
            self.reject_demo(demo)
            nested.unlink()
            nested.mkdir()
            os.link(self.local / 'profile.md', nested / 'book.md')
            self.reject_demo(demo)

    def test_public_build_with_repo_as_configured_root(self):
        with patch.dict(os.environ, OMNI_MEM_DIR=str(dashboard.REPO_ROOT)), \
                patch.object(dashboard, 'build_snapshot', wraps=dashboard.build_snapshot) as build:
            self.assertEqual(self.build('--demo-only'), 0)
        self.assertEqual([call.args[0] for call in build.call_args_list], [dashboard.DEFAULT_DEMO_ROOT])
        payload, _ = unpack(self.html.read_text(encoding='utf-8'))
        self.assertEqual(set(payload['snapshots']), {'demo'})
        self.assertTrue(payload['snapshots']['demo']['rules'])
        self.assertEqual(json.loads(self.snapshot.read_text(encoding='utf-8')), payload['snapshots']['demo'])
        for path in (self.html, self.snapshot):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)

    def test_demo_selected_by_default_still_contains_private_snapshot(self):
        for args in ((), ('--default-mode', 'demo')):
            with self.subTest(args=args):
                for path in (self.html, self.snapshot):
                    path.touch()
                    path.chmod(0o644)
                self.assertEqual(self.build(*args), 0)
                payload, _ = unpack(self.html.read_text(encoding='utf-8'))
                self.assertIn(SENTINEL, json.dumps(payload['snapshots']['local']))
                for path in (self.html, self.snapshot):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_explicit_root_does_not_unprotect_configured_or_default_inputs(self):
        for mode in MODES:
            for target in (self.local / 'profile.md', self.default / 'inbox.md'):
                for output in ('html', 'snapshot'):
                    with self.subTest(mode=mode, target=target, output=output):
                        original = target.read_bytes()
                        with self.assertRaises(ValueError):
                            self.build(*mode, '--root', str(self.other), **{output: target})
                        self.assertEqual(target.read_bytes(), original)
                        self.assertFalse(self.html.exists())
                        self.assertFalse(self.snapshot.exists())

    def test_outputs_must_be_distinct(self):
        for mode in MODES:
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.build(*mode, snapshot=self.html)
            self.assertFalse(self.html.exists())

    def test_invalid_second_destination_never_publishes_first(self):
        for mode in MODES:
            for existing in (False, True):
                with self.subTest(mode=mode, existing=existing):
                    if existing:
                        self.html.write_bytes(b'previous bundle')
                        before = self.html.stat()
                    with self.assertRaises(ValueError):
                        self.build(*mode, snapshot=self.default / 'inbox.md')
                    if existing:
                        self.assertEqual(self.html.read_bytes(), b'previous bundle')
                        after = self.html.stat()
                        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
                        self.html.unlink()
                    else:
                        self.assertFalse(self.html.exists())

    def test_live_fingerprint_ignores_hardlinks_until_sole_link(self):
        root = self.base / 'live'
        root.mkdir()
        (root / 'playbooks').mkdir()
        for target in (root / 'profile.md', root / 'playbooks' / 'book.md'):
            with self.subTest(target=target):
                baseline = dashboard.compute_vault_fingerprint(root)
                outside = self.base / 'outside.md'
                outside.write_bytes(b'first')
                os.link(outside, target)
                self.assertIsNone(dashboard._file_fingerprint(target, root=root))
                self.assertEqual(dashboard.compute_vault_fingerprint(root), baseline)
                outside.write_bytes(b'changed length')
                self.assertEqual(dashboard.compute_vault_fingerprint(root), baseline)
                outside.unlink()
                self.assertNotEqual(dashboard.compute_vault_fingerprint(root), baseline)

    def render(self, reverse=False):
        payload, snapshot = dashboard.build_payload(root=self.local, demo_root=None,
                                                    today=dashboard.DEFAULT_DEMO_TODAY)
        if reverse:
            snapshot['rules'].reverse()
        bundled, script = unpack(dashboard.render_dashboard_html(payload))
        return bundled['snapshots']['local'], script

    def test_ledger_limit_and_first_overflow(self):
        for count in (12, 13):
            with self.subTest(count=count):
                rows = [f'| P{i} | {self.local} | README | active | next | {dashboard.DEFAULT_DEMO_TODAY} |'
                        for i in range(count)]
                (self.local / 'ledger.md').write_text('\n'.join(rows), encoding='utf-8')
                snap, script = self.render()
                ledger = snap['thresholds']['ledger']
                self.assertEqual((ledger['active_count'], ledger['max_active']), (count, 12))
                self.assertEqual(ledger['broken'] + ledger['missing_date'] + ledger['stale'], [])
                self.assertEqual(bool(ledger['warnings']), count == 13)
                # Interpret the bundled comparison and pill guards, not a second copy of the limit.
                count_field, limit_field, op = re.search(
                    r'const ledgerCount = ledger\.(\w+).*?const ledgerLimit = ledger\.(\w+)'
                    r'.*?const ledgerOver = ledgerCount ([<>]=?) ledgerLimit;', script, re.S).groups()
                over = {'>': operator.gt, '>=': operator.ge, '<': operator.lt, '<=': operator.le}[op](
                    ledger[count_field], ledger[limit_field])
                pills = []
                for guard, label in re.findall(r"if \(([^\n]+)\) ledgerPills.push\('<span [^>]+>([^<']+)", script):
                    if {'ledgerOver': over, '!ledgerPills.length': not pills}.get(guard):
                        pills.append(label.strip())
                self.assertEqual(pills, ['活跃项目超限' if count == 13 else '台账状态正常'])

    def test_rule_references_and_decay_rows_keep_declaration_identity(self):
        (self.local / 'profile.md').write_text(
            '- **PREF-01** current\n- **PREF-02** first\n- **PREF-02** second', encoding='utf-8')
        (self.local / 'archive').mkdir()
        (self.local / 'archive' / 'retired-rules.md').write_text(
            '- 2026-03-01 | profile.md | PREF-01 | replaced | previous', encoding='utf-8')
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                snap, script = self.render(reverse)
                # Read the key projection from the bundle. The retired declaration deliberately
                # shares both its original filename and its line number with the current one.
                projection = re.search(r'function ruleKey\(rule\).*?JSON.stringify\(\[(.*?)\]\)',
                                       script, re.S).group(1)
                fields = [re.findall(r'rule\.(\w+)', part) for part in projection.split(',')]

                def key(row):
                    return tuple(next(row[f] for f in choices if row.get(f)) for choices in fields)

                by_key = {key(rule): rule for rule in snap['rules']}
                self.assertEqual(len(by_key), 4)
                decay = snap['thresholds']['rule_decay']
                self.assertCountEqual([(row['line'], by_key[key(row)]['text']) for row in decay],
                                      [(1, 'current'), (2, 'first'), (3, 'second')])
                self.assertEqual(by_key[key(next(r for r in snap['rules'] if r['status'] == 'retired'))]['text'],
                                 'previous')
                # ID-only links resolve one non-retired declaration or offer a choice.
                resolver = script.split('function resolveRule(id) {', 1)[1].split('\n    }', 1)[0]
                excluded = re.search(r'if \(rule.status === "([^"]+)"\) continue;', resolver).group(1)
                duplicate = re.search(r'if \(active\) return (\w+);', resolver).group(1)
                for rule_id, expected in [('PREF-01', 'current'), ('PREF-02', None)]:
                    active = None
                    for rule in snap['rules']:
                        if rule['id'] != rule_id or rule['status'] == excluded:
                            continue
                        if active:
                            active = {'null': None, 'active': active, 'rule': rule}[duplicate]
                            break
                        active = rule
                    self.assertEqual(active and active['text'], expected)
