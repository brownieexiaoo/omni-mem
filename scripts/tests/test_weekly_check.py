"""Exercise the weekly CLI without sending desktop notifications."""

from contextlib import redirect_stderr, redirect_stdout
import datetime as dt
import importlib.util
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('weekly_check', SCRIPTS / 'weekly-check.py')
weekly = importlib.util.module_from_spec(spec)
with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
    spec.loader.exec_module(weekly)

CARRIERS = ('AGENTS.md', 'profile.md', 'ledger.md', 'inbox.md')


class WeeklyCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'vault'
        (self.root / 'playbooks').mkdir(parents=True)
        for name in CARRIERS:
            (self.root / name).touch()
        runner = patch.object(weekly.subprocess, 'run')
        self.notify = runner.start()
        self.addCleanup(runner.stop)

    def check(self, expected, *, dry_run=True):
        args = ['weekly-check.py'] + (['--dry-run'] if dry_run else [])
        env = {'OMNI_MEM_DIR': str(self.root), 'OMNI_MEM_DOCS_ROOT': str(self.root / 'docs')}
        out, err = StringIO(), StringIO()
        with patch.object(os, 'environ', env), patch.object(sys, 'argv', args), \
                redirect_stdout(out), redirect_stderr(err):
            code = weekly.main()
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        if dry_run:
            self.notify.assert_not_called()
        return out.getvalue(), err.getvalue()

    def test_healthy_dry_run_and_notification(self):
        report, errors = self.check(0)
        self.assertIn('结构错误: 无', report)
        self.assertIn('预警项: 无', report)
        self.assertEqual(errors, '')
        self.check(0, dry_run=False)
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0][:2], ['/usr/bin/osascript', '-e'])

    def test_threshold_warnings_only(self):
        (self.root / 'AGENTS.md').write_bytes(b'x' * 3073)
        (self.root / 'inbox.md').write_bytes(b'x' * 6144)
        (self.root / 'playbooks/a.md').write_text(
            ''.join(f'- **A-{i:02}** rule\n' for i in range(1, 31)), encoding='utf-8')
        report, _ = self.check(0)
        for warning in ('AGENTS.md 超限', '收件箱达阈值', 'a.md 建议压缩'):
            self.assertIn(warning, report)

    def test_secondary_machine_missing_project_is_advisory(self):
        (self.root / 'ledger.md').write_text(
            f'| Alpha | absent | index | active | continue | {dt.date.today()} |\n', encoding='utf-8')
        report, _ = self.check(0)
        self.assertIn('失效路径: Alpha', report)
        self.assertIn('跨机提示', report)

    def test_forgetting_advisory_clears_after_archive_only_hit(self):
        today = dt.date.today()
        old = today - dt.timedelta(days=91)
        for name, rule in [('profile.md', 'PREF-01'), ('playbooks/a.md', 'A-01')]:
            (self.root / name).write_text(f'- **{rule}** old [生效:{old} | 活跃:{old}]', encoding='utf-8')
        before, _ = self.check(0)
        self.assertIn('PREF-01(profile.md', before)
        self.assertIn('A-01(a.md', before)
        (self.root / 'archive').mkdir()
        (self.root / f'archive/inbox-{today:%Y-%m}.md').write_text(
            f'- INB-{today:%Y%m%d}-01 | {today} | omp | global | 纠错 | example | 命中：PREF-01、A-01\n',
            encoding='utf-8')
        after, _ = self.check(0)
        self.assertIn('预警项: 无', after)
        self.assertEqual(after.count('待遗忘候选 0 条'), 2)

    def test_each_required_carrier_missing_or_unsafe(self):
        for name in CARRIERS:
            path = self.root / name
            for condition in ('missing', 'hardlinked'):
                with self.subTest(name=name, condition=condition):
                    alias = self.root / 'alias'
                    if condition == 'missing':
                        path.unlink()
                    else:
                        os.link(path, alias)
                    try:
                        report, _ = self.check(1)
                        self.assertIn('结构错误: ' + name, report)
                    finally:
                        if condition == 'missing':
                            path.touch()
                        else:
                            alias.unlink()

    def test_existing_unsafe_playbook_is_structural_error(self):
        outside = self.root.parent / 'outside.md'
        outside.touch()
        (self.root / 'playbooks/a.md').symlink_to(outside)
        report, _ = self.check(1)
        self.assertIn('结构错误: playbooks/a.md', report)

    def test_duplicate_active_rule_is_structural_error(self):
        for name in ('profile.md', 'playbooks/a.md'):
            (self.root / name).write_text('- **PREF-01** duplicate', encoding='utf-8')
        report, _ = self.check(1)
        self.assertIn('活跃规则 ID 重复: PREF-01', report)

    def test_notification_failure_does_not_mask_structural_error(self):
        for failure in (FileNotFoundError('osascript'), subprocess.CalledProcessError(1, 'osascript')):
            with self.subTest(failure=failure):
                self.notify.side_effect = failure
                _, errors = self.check(2, dry_run=False)
                self.assertIn('周体检通知失败', errors)
                path = self.root / 'ledger.md'
                path.unlink()
                try:
                    report, errors = self.check(1, dry_run=False)
                    self.assertIn('结构错误: ledger.md', report)
                    self.assertIn('周体检通知失败', errors)
                finally:
                    path.touch()
