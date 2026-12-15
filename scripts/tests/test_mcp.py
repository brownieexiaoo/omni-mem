"""Offline MCP contract tests over disposable Markdown and in-memory stdio."""

from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]), \
        patch.object(sys, 'dont_write_bytecode', True):
    import omni_mem_core as core
    import omni_mem_mcp as mcp


BOOK = '''## Rules
- **DOC-01** lighthouse dated [生效:2026-01-01 | 活跃:2026-01-01]
```markdown
## 变更记录
- **DOC-02** lighthouse example
```
~~~
- **DOC-03** lighthouse example
~~~
- See **DOC-04** lighthouse reference
- **DOC-05** lighthouse undated
## 变更记录
- **DOC-06** lighthouse history
'''


class MemoryToolsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / 'playbooks').mkdir()
        (self.root / 'playbooks/docs.md').write_text(BOOK, encoding='utf-8')
        (self.root / 'profile.md').write_text(
            '## 跨任务协作偏好\n```\n## 跨项目硬红线\n- **PREF-00** example\n```\n'
            '- **PREF-01** concise\n## 跨项目硬红线\n- **SEC-01** safety\n', encoding='utf-8')
        self.ledger('BlueSky')
        self.memory = mcp.MemoryTools(self.root, 'omp', 'test', telemetry=True)

    def ledger(self, *keys):
        rows = [f'| {key} | docs | index | active | continue | 2026-06-01 |\n' for key in keys]
        (self.root / 'ledger.md').write_text(''.join(rows), encoding='utf-8')

    def events(self):
        data = core.read_telemetry_events(self.root)
        self.assertEqual(data['malformed_lines'], 0)
        return data['events']

    def test_profile_section_ignores_fenced_heading(self):
        section = self.memory.get_profile('preferences')
        self.assertEqual(section['rule_ids'], ['PREF-01'])
        self.assertIn('concise', section['markdown'])
        self.assertNotIn('safety', section['markdown'])
        self.assertEqual(self.memory.get_profile()['rule_ids'], ['PREF-01', 'SEC-01'])

    def test_formal_rule_parity_across_tools(self):
        expected = ['DOC-01', 'DOC-05']
        listed, = self.memory.list_playbooks()['playbooks']
        self.assertEqual(listed['rule_count'], len(expected))
        self.assertEqual(listed['rule_ids'], expected)
        for name in ('docs', 'docs.md'):
            book = self.memory.get_playbook(name)
            self.assertEqual(book['rule_ids'], expected)
            self.assertEqual(book['markdown'], BOOK)
        hits = self.memory.search_memory('lighthouse')['hits']
        self.assertCountEqual([hit['id'] for hit in hits], expected)
        for hit in hits:
            self.assertEqual(hit['rule_ids'], [hit['id']])
            self.assertEqual(hit['source_file'], listed['file'])
        result = self.memory.ack_rules([f'DOC-{i:02}' for i in range(1, 7)] + ['DOC-01'])
        self.assertEqual(result['acknowledged'], expected)
        self.assertEqual(result['unknown'], ['DOC-02', 'DOC-03', 'DOC-04', 'DOC-06'])
        self.assertTrue(result['recorded'])
        event, = [row for row in self.events() if row['event'] == 'hit']
        self.assertEqual(event['rules'], expected)
        self.assertEqual((self.root / 'playbooks/docs.md').read_text(encoding='utf-8'), BOOK)

    def test_ack_resolves_ledger_spelling_and_allows_global_scope(self):
        self.memory.ack_rules(['DOC-01'], project_key='  bLUESky ')
        for key in ('', '   ', None):
            self.assertTrue(self.memory.ack_rules(['DOC-01'], project_key=key)['recorded'])
        self.assertCountEqual([row['project'] for row in self.events()], ['BlueSky', '', '', ''])

    def test_explicit_global_scope_needs_no_ledger_row(self):
        result = self.memory.ack_rules(['DOC-01'], project_key='global')
        self.assertTrue(result['recorded'])
        event, = self.events()
        self.assertIn(event['project'], ('', 'global'))

    def test_unknown_or_ambiguous_project_does_not_record(self):
        for keys in [('Other',), ('BlueSky', 'bluesky'), ('BlueSky', 'BlueSky')]:
            with self.subTest(keys=keys):
                self.ledger(*keys)
                with self.assertRaisesRegex(mcp.ToolError, 'project_key'):
                    self.memory.ack_rules(['DOC-01'], project_key='BlueSky')
                self.assertEqual(self.events(), [])

    def test_duplicate_active_rule_rejects_entire_ack(self):
        (self.root / 'playbooks/other.md').write_text('- **DOC-05** duplicate', encoding='utf-8')
        with self.assertRaisesRegex(mcp.ToolError, 'DOC-05'):
            self.memory.ack_rules(['DOC-01', 'DOC-05'])
        self.assertEqual(self.events(), [])

    def test_ledger_lookup_logs_only_matched_canonical_key(self):
        query = 'unregistered-client-948'
        self.assertEqual(self.memory.get_ledger(query)['projects'], [])
        event, = self.events()
        self.assertEqual(event['project'], '')
        self.assertEqual(event['tool'], 'get_ledger')
        for path in (self.root / 'telemetry').glob('events-*.jsonl'):
            self.assertNotIn(query, path.read_text(encoding='utf-8').casefold())
        project, = self.memory.get_ledger('bluesky')['projects']
        self.assertEqual(project['project_key'], 'BlueSky')
        self.assertCountEqual([event['project'] for event in self.events()], ['', 'BlueSky'])

    def test_stdio_newlines_and_byte_counted_frames(self):
        def frame(request, legacy=False):
            body = json.dumps(dict(request, jsonrpc='2.0'), ensure_ascii=False).encode('utf-8')
            if legacy:
                return f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii') + body
            return body + b'\n'

        data = b''.join([
            frame({'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}}),
            frame({'method': 'notifications/initialized'}),
            frame({'id': 2, 'method': 'tools/list'}),
            frame({'id': 'ack', 'method': 'tools/call', 'params': {'name': 'ack_rules',
                   'arguments': {'rule_ids': ['DOC-05'], 'note': '测试', 'project_key': 'bluesky'}}}, True),
            frame({'id': 4, 'method': 'tools/call', 'params': {'name': 'get_playbook', 'arguments': {}}}),
            frame({'id': 5, 'method': 'unknown'}),
            b'Content-Length: 50\r\n\r\n{}',
        ])
        output = StringIO()
        with patch.object(sys, 'stdin', SimpleNamespace(buffer=BytesIO(data))), redirect_stdout(output):
            mcp.serve(self.memory)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([row['id'] for row in responses], [1, 2, 'ack', 4, 5, None])
        self.assertTrue(all(row['jsonrpc'] == '2.0' for row in responses))
        self.assertEqual(responses[0]['result']['protocolVersion'], '2025-03-26')
        self.assertIn('ack_rules', [tool['name'] for tool in responses[1]['result']['tools']])
        ack = json.loads(responses[2]['result']['content'][0]['text'])
        self.assertEqual(ack['acknowledged'], ['DOC-05'])
        self.assertTrue(responses[3]['result']['isError'])
        self.assertEqual(responses[4]['error']['code'], -32601)
        self.assertEqual(responses[5]['error']['code'], -32700)
        event, = self.events()
        self.assertEqual(event['project'], 'BlueSky')
        self.assertNotIn('测试', json.dumps(event, ensure_ascii=False))
