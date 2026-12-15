"""Telemetry schema parity and safe append regressions, using only synthetic data."""

import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]):
    import omni_mem_core as core


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'vault'
        self.directory = self.root / 'telemetry'
        self.directory.mkdir(parents=True)
        (self.root / 'profile.md').touch()
        (self.root / 'ledger.md').write_text(
            '| BlueSky | docs | index | active | continue | 2026-01-01 |\n', encoding='utf-8')
        self.base = {'agent': 'omp', 'event': 'hit', 'file': 'profile.md', 'rules': ['PREF-01']}

    def record(self, **fields):
        return {**self.base, 'event_id': 'fixture', 'ts': '2026-01-01T13:45:12Z', **fields}

    def write_rows(self, rows, month='2026-01'):
        path = self.directory / f'events-{month}.jsonl'
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    def assert_skipped(self, rows):
        good = self.record(event_id='good')
        self.write_rows([*rows, good])
        result = core.read_telemetry_events(self.root)
        self.assertEqual(result['malformed_lines'], len(rows))
        self.assertEqual(result['events'], [dict(good, project='')])

    def assert_rejected(self, **changes):
        with self.assertRaises(ValueError):
            core.normalize_telemetry_record(self.record(**changes), root=self.root)
        with self.assertRaises(ValueError):
            core.append_telemetry_event(self.root, **{**self.base, **changes})

    def test_append_normalize_and_read_have_same_canonical_form(self):
        for fields in ({'project_key': '  BLUEsky '}, {'project': 'bluesky'},
                       {'project': 'BlueSky', 'project_key': 'BLUESKY'}):
            with self.subTest(fields=fields):
                written = core.append_telemetry_event(self.root, **self.base, **fields)
                self.assertEqual(written['project'], 'BlueSky')
                self.assertNotIn('project_key', written)
                self.assertEqual(core.normalize_telemetry_record(written, root=self.root), written)
                self.assertIn(written, core.read_telemetry_events(self.root)['events'])
        result = core.read_telemetry_events(self.root)
        self.assertEqual(result['malformed_lines'], 0)
        self.assertEqual(len({row['event_id'] for row in result['events']}), 3)

    def test_historical_alias_normalizes_and_conflicting_aliases_fail(self):
        legacy = self.record(project_key=' bluesky ')
        self.write_rows([legacy])
        self.assertEqual(core.read_telemetry_events(self.root)['events'], [self.record(project='BlueSky')])
        conflict = {'project': 'BlueSky', 'project_key': 'Other'}
        self.assert_rejected(**conflict)
        self.assert_skipped([self.record(**conflict)])

    def test_timestamp_requires_real_calendar_date_time_and_valid_offset(self):
        accepted = ['2024-02-29T00:00:00', '2026-01-01T13:45:12Z',
                    '2026-01-01T13:45:12.123456+08:00', '2026-01-01T13:45:12-04:30']
        rows = [self.record(event_id=str(i), ts=ts) for i, ts in enumerate(accepted)]
        self.write_rows(rows)
        self.assertEqual([row['ts'] for row in core.read_telemetry_events(self.root)['events']], accepted)
        invalid = ['', '2026-01-01', '2026-01-01 12:00:00', '2026-01-01T12:00',
                   '2026-02-29T12:00:00Z', '2026-01-01T24:00:00Z', '2026-01-01T12:00:00+24:00',
                   '2026-01-01T12:00:00-07:60', '2026-01-01T12:00:00Zextra', '20260101T120000']
        bad = [self.record(ts=ts) for ts in invalid]
        for row in bad:
            with self.subTest(ts=row['ts']), self.assertRaises(ValueError):
                core.normalize_telemetry_record(row, root=self.root)
        self.assert_skipped(bad)

    def test_missing_ids_count_as_malformed_and_duplicates_keep_first_across_months(self):
        missing = self.record()
        del missing['event_id']
        for row in (missing, self.record(event_id='   ')):
            with self.assertRaises(ValueError):
                core.normalize_telemetry_record(row, root=self.root)
        self.write_rows([missing, self.record(event_id='   '), self.record(event_id=' one '),
                         self.record(event_id='one', event='read')])
        self.write_rows([self.record(event_id='one', event='write'), self.record(event_id='two')], '2026-02')
        data = core.read_telemetry_events(self.root)
        self.assertEqual(data['malformed_lines'], 2)
        self.assertEqual([(row['event_id'], row['event']) for row in data['events']],
                         [('one', 'hit'), ('two', 'hit')])

    def test_unknown_fields_nested_objects_and_invalid_enums(self):
        changes = [{'extra': 'not allowed'}, {'session': {'name': 'nested'}}, {'rules': [['PREF-01']]},
                   {'rules': [{'id': 'PREF-01'}]}, {'rules': 'PREF-01'}, {'confidence': 1},
                   {'agent': 'unlisted'}, {'event': 'unlisted'}, {'signal': 'unlisted'}]
        for fields in changes:
            with self.subTest(fields=fields):
                if 'extra' in fields:
                    with self.assertRaises(ValueError):
                        core.normalize_telemetry_record(self.record(**fields), root=self.root)
                else:
                    self.assert_rejected(**fields)
        self.assert_skipped([self.record(**fields) for fields in changes] + [[], None])

    def test_unsafe_file_references_rejected_on_write_and_read(self):
        outside = self.root.parent / 'outside.md'
        outside.touch()
        (self.root / 'escape.md').symlink_to(outside)
        os.link(self.root / 'profile.md', self.root / 'alias.md')
        refs = ['../outside.md', str(outside), 'escape.md', 'alias.md', 'profile.md', 'telemetry',
                'playbooks/../index.md', 'a\\b.md', '~/docs.md', 'https://example.invalid/doc',
                '.' + 'env' + '.test']
        for ref in refs:
            with self.subTest(ref=ref):
                self.assert_rejected(file=ref)
        # Keep the positive control in assert_skipped readable without changing any rejected path.
        self.base['file'] = 'ledger.md'
        self.assert_skipped([self.record(file=ref) for ref in refs])

    def test_synthetic_credentials_rejected_and_counted_without_persisting(self):
        samples = [
            '='.join(('_'.join(('SERVICE', 'API', 'KEY')), 'sample')),
            '='.join(('_'.join(('CI', 'ACCESS', 'TOKEN')), 'sample')),
            ':'.join(('pass' + 'word', 'x')),
            '='.join(('p' + 'wd', '1')),
            ''.join(('http', '://', 'user', ':', 'x', '@', 'example.invalid')),
            ' '.join(('Bea' + 'rer', 'x' * 18)),
        ]
        bad = []
        for index, value in enumerate(samples):
            for field in ('session', 'rules'):
                with self.subTest(index=index, field=field):
                    changes = {field: [value] if field == 'rules' else value}
                    self.assert_rejected(**changes)
                    bad.append(self.record(**changes))
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assert_skipped(bad)

    def test_hardlinked_destination_rejected_before_newline_or_append(self):
        class FixedClock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 1, 15, 12, tzinfo=dt.timezone.utc)

        original = self.root.parent / 'original.txt'
        original.write_bytes(b'partial record')
        target = self.directory / 'events-2026-01.jsonl'
        os.link(original, target)
        with patch.object(core.dt, 'datetime', FixedClock), self.assertRaises(ValueError):
            core.append_telemetry_event(self.root, **self.base)
        self.assertEqual(original.read_bytes(), b'partial record')
        self.assertEqual(target.read_bytes(), b'partial record')
