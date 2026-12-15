"""Markdown authority, rule lifetimes and filesystem boundaries in disposable vaults."""

import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import omni_mem_core as core
sys.path.pop(0)


TODAY = dt.date(2026, 6, 30)
OLD = '[生效:2025-01-01 | 活跃:2025-01-01]'


class CoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'vault'
        self.root.mkdir()
        for directory in ('archive', 'playbooks', 'telemetry'):
            (self.root / directory).mkdir()
        for name in ('AGENTS.md', 'profile.md', 'ledger.md', 'inbox.md'):
            self.write(name, '')

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding='utf-8')
        return path

    def snapshot(self):
        return core.build_snapshot(self.root, today=TODAY, check_paths=False)

    def test_archive_move_preserves_hit_not_disposition_date(self):
        self.write('profile.md', f'- **PREF-01** example {OLD}')
        row = '- INB-20260501-01 | 2026-05-01 | omp | global | 纠错 | example | 命中：PREF-01'
        self.write('inbox.md', row)
        before = self.snapshot()['rules']
        self.write('inbox.md', '')
        self.write('archive/inbox-2026-05.md', row + ' | 处理：2026-06-29 已归档 PREF-02')
        latest, warnings = core.collect_latest_hits([], core.archived_inbox_entries(self.root), today=TODAY)
        self.assertEqual(latest, {'PREF-01': dt.date(2026, 5, 1)})
        self.assertEqual(warnings, [])
        after = self.snapshot()['rules']
        self.assertEqual(before, after)
        self.assertEqual(after[0]['status'], 'forgetting')
        self.assertEqual(after[0]['idle_days'], 60)

    def test_unordered_records_use_latest_valid_date_per_rule(self):
        live = [{'date': '2026-04-01', 'rule_ids': ['A-01', 'B-01']},
                {'date': '2026-02-30', 'rule_ids': ['C-01']},
                {'date': None, 'rule_ids': ['C-01']}]
        archived = [{'date': '2026-06-01', 'rule_ids': ['A-01']},
                    {'date': '2026-07-01', 'rule_ids': ['B-01', 'C-01']},
                    {'date': '2026-03-01', 'rule_ids': ['A-01', 'B-01']}]
        for entries in (archived, reversed(archived)):
            hits, warnings = core.collect_latest_hits(live, entries, today=TODAY)
            self.assertEqual(hits, {'A-01': dt.date(2026, 6, 1), 'B-01': dt.date(2026, 4, 1)})
            self.assertIn('2026-07-01', ' '.join(warnings))

    def test_duplicate_inbox_id_reports_both_sources_and_keeps_newest_hit(self):
        entry = {'id': 'INB-20260501-01', 'date': '2026-05-01', 'rule_ids': ['A-01'], 'line': 3}
        archived = dict(entry, file='archive/inbox-2026-05.md', date='2026-05-10', line=7)
        hits, warnings = core.collect_latest_hits([entry], [archived], today=TODAY)
        self.assertEqual(hits['A-01'], dt.date(2026, 5, 10))
        self.assertEqual(len(warnings), 1)
        for detail in (entry['id'], 'inbox.md:L3', 'archive/inbox-2026-05.md:L7'):
            self.assertIn(detail, warnings[0])

    def test_telemetry_is_not_implicitly_activity(self):
        self.write('profile.md', f'- **PREF-01** example {OLD}')
        event = {'event_id': 'ack', 'ts': '2026-06-30T10:00:00Z', 'agent': 'omp', 'event': 'hit',
                 'tool': 'ack_rules', 'rules': ['PREF-01'], 'file': 'profile.md'}
        self.write('telemetry/events-2026-06.jsonl', json.dumps(event))
        self.assertEqual(core.read_telemetry_events(self.root)['events'][0]['rules'], ['PREF-01'])
        self.assertEqual(self.snapshot()['rules'][0]['status'], 'forgetting')
        hits, warnings = core.collect_latest_hits([], [], today=TODAY, explicit_hits={
            'PREF-01': TODAY, 'PREF-02': '2026-07-01', 'PREF-03': 'invalid'})
        self.assertEqual(hits, {'PREF-01': TODAY})
        self.assertIn('PREF-02', ' '.join(warnings))
        self.assertEqual(core.parse_profile(self.root, TODAY, hits)['rules'][0]['status'], 'active')

    def test_decay_boundaries_and_newer_markdown_activity(self):
        for days, expected in ((44, 'active'), (45, 'approaching'), (59, 'approaching'),
                               (60, 'forgetting'), (90, 'forgetting'), (91, 'forgetting')):
            with self.subTest(days=days):
                day = TODAY - dt.timedelta(days=days)
                parsed = core.parse_rule_document([f'- **A-01** example {OLD}'], 'playbooks/a.md',
                                                  TODAY, {'A-01': day})
                rule, = parsed['rules']
                self.assertEqual((rule['status'], rule['idle_days']), (expected, days))
                self.assertEqual(bool(parsed['forgetting']), days >= 60)
        line = f'- **A-01** example [生效:2025-01-01 | 活跃:{TODAY}]'
        rule, = core.parse_rule_document([line], 'playbooks/a.md', TODAY, {'A-01': day})['rules']
        self.assertEqual(rule['idle_days'], 0)

    def test_exemptions_and_basic_info(self):
        lines = ['## 基本信息', f'- **PREF-01** identity {OLD}', '## 跨任务协作偏好',
                 f'- **PREF-02** always {OLD} `[常驻]`', f'- **SEC-01** safety {OLD}']
        parsed = core.parse_rule_document(lines, 'profile.md', TODAY)
        self.assertIn('identity', parsed['basic_info'][0])
        self.assertEqual([(r['id'], r['status']) for r in parsed['rules']],
                         [('PREF-02', 'permanent'), ('SEC-01', 'permanent')])
        self.assertEqual(parsed['forgetting'], [])
        book = core.parse_rule_document(lines[-2:], 'playbooks/a.md', TODAY)
        self.assertEqual([r['status'] for r in book['rules']], ['permanent', 'permanent'])

    def test_fences_prose_undated_rules_and_changelog_cutoff(self):
        for fence in ('```', '~~~'):
            with self.subTest(fence=fence):
                lines = ['## Rules', fence + 'markdown', '## 变更记录', '- **A-01** example', fence,
                         f'- See **A-02** {OLD}', f'**A-03** {OLD}', '- **A-04** undated',
                         f'- **A-05** dated {OLD}', '## 变更记录', '- **A-06** historical',
                         '## Appendix', '- **A-07** appendix']
                parsed = core.parse_rule_document(lines, 'playbooks/a.md', TODAY)
                self.assertEqual([(r['id'], r['line']) for r in parsed['rules']], [('A-04', 8), ('A-05', 9)])
                self.assertIsNone(parsed['rules'][0]['active_date'])
                self.assertEqual(parsed['rules'][0]['status'], 'active')
                self.assertEqual(parsed['changelog_items'], 1)
                self.assertEqual(len(parsed['forgetting']), 1)
                self.assertIn('A-05', parsed['forgetting'][0])

    def test_duplicate_active_ids_within_and_across_files(self):
        self.write('profile.md', '- **PREF-01** first\n- **PREF-01** second\n- **PREF-02** third')
        self.write('playbooks/a.md', '- **PREF-02** fourth')
        errors = self.snapshot()['pulse']['errors']
        self.assertEqual(len(errors), 2)
        for rule, first, second in [('PREF-01', 'profile.md:L1', 'profile.md:L2'),
                                    ('PREF-02', 'profile.md:L3', 'playbooks/a.md:L1')]:
            self.assertTrue(any(all(part in error for part in (rule, first, second)) for error in errors), errors)

    def test_retired_rule_does_not_collide_with_active_id(self):
        self.write('profile.md', '- **PREF-01** current')
        self.write('archive/retired-rules.md', '- 2026-03-01 | profile.md | PREF-01 | replaced | previous')
        snapshot = self.snapshot()
        self.assertEqual(snapshot['pulse']['errors'], [])
        self.assertEqual(snapshot['hero']['active_rules_total'], 1)
        self.assertCountEqual([(r['text'], r['status']) for r in snapshot['rules']],
                              [('current', 'active'), ('previous', 'retired')])

    def test_hardlink_refused_until_last_alias_removed(self):
        path = self.write('profile.md', 'data')
        alias = self.root / 'alias.md'
        os.link(path, alias)
        for linked in (path, alias):
            self.assertIsNone(core.safe_read_bytes(linked, root=self.root))
        alias.unlink()
        self.assertEqual(core.safe_read_bytes(path, root=self.root), b'data')

    def test_symlinks_must_resolve_within_root(self):
        inside = self.write('profile.md', 'inside')
        outside = self.write('../outside.md', 'outside').resolve()
        alias = self.root / 'alias.md'
        alias.symlink_to(inside)
        self.assertEqual(core.safe_read_bytes(alias, root=self.root), b'inside')
        alias.unlink()
        alias.symlink_to(outside)
        self.assertIsNone(core.safe_read_bytes(alias, root=self.root))
        self.assertIsNone(core.safe_read_bytes(outside, root=self.root))
        (self.root / 'escape').symlink_to(self.root.parent, target_is_directory=True)
        self.assertIsNone(core.safe_read_bytes(self.root / 'escape/outside.md', root=self.root))
