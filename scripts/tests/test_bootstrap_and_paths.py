"""Offline onboarding regressions. Only disposable vaults and homes are writable."""

import datetime
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
CODE_LINK = Path('.local/share/omni-mem')
CLIENTS = {
    'antigravity': '.gemini/config/mcp_config.json',
    'codex': '.codex/config.toml',
    'pi': '.pi/agent/mcp.json',
    'omp': '.omp/agent/mcp.json',
    'opencode': '.config/opencode/opencode.json',
}
SERVER = 'omni-mem-mcp'
START = '<!-- omni-mem:start -->'
END = '<!-- omni-mem:end -->'


def snapshot(directory):
    # Include dangling links and empty directories without following the vault link.
    return {p.relative_to(directory): os.readlink(p) if p.is_symlink() else
            p.read_bytes() if p.is_file() else None for p in directory.rglob('*')}


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'test home'
        self.home.mkdir()
        self.repo = self.root / 'test vault'
        self.scripts = self.repo / 'scripts'
        self.scripts.mkdir(parents=True)
        for name in ('omni_mem_core.py', 'omni_mem_mcp.py', 'weekly-check.py'):
            shutil.copy2(SCRIPTS / name, self.scripts)
        for name in ('AGENTS.md', 'profile.md', 'inbox.md'):
            (self.repo / name).write_text('# Example\n', encoding='utf-8')
        (self.repo / 'playbooks').mkdir()
        (self.repo / 'ledger.md').write_text(
            '| 项目名 | 路径 | 入口 | 状态 | 下一步 | 日期 |\n'
            '| --- | --- | --- | --- | --- | --- |\n'
            f'| Demo | `work/demo` | README.md | active | review | {datetime.date.today()} |\n',
            encoding='utf-8')
        self.env = {
            'HOME': str(self.home), 'TMPDIR': str(self.root), 'PATH': os.environ['PATH'],
            'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1',
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_ALLOW_PROTOCOL': 'file', 'GIT_TERMINAL_PROMPT': '0',
        }

    def command(self, *args):
        result = subprocess.run(args, cwd=self.scripts, env=self.env, capture_output=True,
                                encoding='utf-8', timeout=15, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, f'{args!r}\n{result.stdout}\n{result.stderr}')
        return result.stdout

    def seed_clients(self):
        originals = {}
        for client, relative in CLIENTS.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            if client == 'codex':
                text = 'model = "example"\n\n[mcp_servers.example]\ncommand = "echo"\n'
            else:
                key = 'mcp' if client == 'opencode' else 'mcpServers'
                server = {'type': 'local', 'command': ['echo']} if client == 'opencode' else {'command': 'echo'}
                text = json.dumps({'theme': 'example', key: {'example': server}})
            path.write_text(text, encoding='utf-8')
            originals[path] = text
        return originals

    def assert_link(self, path, target):
        self.assertTrue(path.is_symlink(), path)
        self.assertTrue(path.samefile(target), path)

    def read_json(self, path):
        def unique(pairs):
            obj = dict(pairs)
            self.assertEqual(len(obj), len(pairs), f'duplicate key in {path}')
            return obj
        return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)

    def assert_weekly_launch_agent(self, docs_root=None, *, code_root=None, vault_root=None):
        agents = self.home / 'Library/LaunchAgents'
        self.assertEqual({path.name for path in agents.iterdir()},
                         {'local.omni-mem.weekly-check.plist'})
        raw = (agents / 'local.omni-mem.weekly-check.plist').read_bytes()
        for placeholder in (b'__HOME__', b'__OMNI_MEM_DIR__', b'__OMNI_MEM_CODE_DIR__'):
            self.assertNotIn(placeholder, raw)
        plist = plistlib.loads(raw)
        self.assertEqual(plist['Label'], 'local.omni-mem.weekly-check')
        code_link = self.home / CODE_LINK
        vault_link = self.home / '.omni-mem'
        expected_code = code_root or self.repo
        expected_vault = vault_root or self.repo
        args = plist['ProgramArguments']
        self.assertEqual(args, [
            '/usr/bin/python3',
            str(code_link / 'scripts/weekly-check.py'),
            '--root',
            str(vault_link),
        ])
        self.assertTrue(Path(args[1]).samefile(expected_code / 'scripts/weekly-check.py'))
        self.assertTrue(Path(args[3]).samefile(expected_vault))
        self.assertEqual(plist['EnvironmentVariables']['OMNI_MEM_DIR'], str(vault_link))
        if docs_root is not None:
            self.assertEqual(plist['EnvironmentVariables']['OMNI_MEM_DOCS_ROOT'], str(docs_root))
        for key in ('StandardOutPath', 'StandardErrorPath'):
            self.assertEqual(Path(plist[key]).parent, self.home / 'Library/Logs')


class ProjectPaths(Sandbox):
    def setUp(self):
        super().setUp()
        self.env['OMNI_MEM_DIR'] = str(self.repo)
        self.docs = self.home / 'other docs'
        (self.docs / 'work/demo').mkdir(parents=True)

    def test_project_base(self):
        def paths():
            return json.loads(self.command(sys.executable, '-c', '''
import json
from omni_mem_core import resolve_docs_root, resolve_project_path
print(json.dumps([str(resolve_docs_root()), str(resolve_project_path('`work/demo`'))]))
'''))
        default = self.home / 'my-docs'
        self.assertEqual(paths(), [str(default), str(default / 'work/demo')])
        self.env['OMNI_MEM_DOCS_ROOT'] = str(self.docs)
        self.assertEqual(paths(), [str(self.docs), str(self.docs / 'work/demo')])

    def test_mcp_ledger(self):
        def ledger():
            return json.loads(self.command(sys.executable, '-c', '''
import json
from omni_mem_core import resolve_root
from omni_mem_mcp import MemoryTools
print(json.dumps(MemoryTools(resolve_root(), 'manual', None, False).get_ledger()))
'''))
        default = ledger()
        self.assertEqual(default['path_base'], '~/my-docs/')
        self.assertEqual(default['projects'][0]['resolved_path'], str(self.home / 'my-docs/work/demo'))
        self.env['OMNI_MEM_DOCS_ROOT'] = str(self.docs)
        custom = ledger()
        self.assertEqual(custom['path_base'], str(self.docs))
        self.assertEqual(custom['projects'][0]['resolved_path'], str(self.docs / 'work/demo'))

    def test_weekly_missing_only_on_this_machine(self):
        args = (sys.executable, 'weekly-check.py', '--dry-run')
        missing = self.command(*args)
        self.assertIn(f'- 项目基准目录: {self.home / "my-docs"}', missing.splitlines())
        self.assertIn('失效路径: Demo', missing)
        self.assertRegex(missing, r'跨机|跨设备|多机|多设备|本机|当前设备|这台|其他设备|换机')
        self.assertRegex(missing, r'(?:不|勿|别|禁止|避免|无需|不能)[^。\n]*归档')
        self.env['OMNI_MEM_DOCS_ROOT'] = str(self.docs)
        present = self.command(*args)
        self.assertIn(f'- 项目基准目录: {self.docs}', present.splitlines())
        self.assertNotIn('失效路径', present)
        self.assertNotIn('归档', present)


class Installation(Sandbox):
    def setUp(self):
        super().setUp()
        for name in ('bootstrap.py', 'secret-guard.py'):
            shutil.copy2(SCRIPTS / name, self.scripts)
        templates = self.scripts / 'launchd'
        templates.mkdir()
        shutil.copy2(SCRIPTS / 'launchd/local.omni-mem.weekly-check.plist.template', templates)
        shutil.copytree(SCRIPTS.parent / '.githooks', self.repo / '.githooks')
        self.skill = Path('skills/omni-mem/SKILL.md')
        (self.repo / self.skill).parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS.parent / self.skill, self.repo / self.skill)
        # Limit executable lookup to the tools needed for installation, never launchctl.
        tools = self.root / 'bin'
        tools.mkdir()
        (tools / 'git').symlink_to(shutil.which('git'))
        (tools / 'python3').symlink_to(sys.executable)
        self.env['PATH'] = str(tools)
        self.command('git', 'init', str(self.repo))
        self.skills = self.home / '.gemini/config/skills.json'
        self.manifest = self.home / '.config/omni-mem/bootstrap-manifest.json'

    def bootstrap(self, *flags, status=0):
        result = subprocess.run(
            [sys.executable, 'bootstrap.py', '--repo', self.repo, '--home', self.home, *flags],
            cwd=self.scripts, env=self.env, capture_output=True, encoding='utf-8',
            timeout=15, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        return result


class Bootstrap(Installation):

    def test_dry_run_changes_nothing(self):
        self.seed_clients()
        before = snapshot(self.home)
        config = self.repo / '.git/config'
        git_before = config.read_bytes()
        self.bootstrap('--dry-run')
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(config.read_bytes(), git_before)

    def test_merge_and_repeat(self):
        originals = self.seed_clients()
        self.bootstrap()
        self.assert_link(self.home / CODE_LINK, self.repo)
        self.assert_link(self.home / '.omni-mem', self.repo)
        self.assertEqual(self.command('git', 'config', '--local', '--get', 'core.hooksPath').strip(), '.githooks')
        installed = self.home / '.agents' / self.skill
        self.assertTrue(installed.is_symlink() or installed.parent.is_symlink())
        self.assertTrue(installed.samefile(self.repo / self.skill))
        skills = self.read_json(self.skills)
        paths = re.findall(r'"path":\s*"([^"]+)"', json.dumps(skills))
        self.assertEqual(sum(p in ('~/.agents/skills', str(self.home / '.agents/skills')) for p in paths), 1)

        for client, relative in CLIENTS.items():
            with self.subTest(client=client):
                path = self.home / relative
                self.assert_link(path.parent / 'AGENTS.md', self.repo / 'AGENTS.md')
                backups = list(path.parent.glob(path.name + '.bak.*'))
                self.assertEqual([p.read_text(encoding='utf-8') for p in backups], [originals[path]])
                if client == 'codex':
                    text = path.read_text(encoding='utf-8')
                    self.assertIn(originals[path].strip(), text)
                    # tomllib is unavailable on Python 3.9 and 3.10.
                    sections = re.split(r'''(?m)^\[mcp_servers\.["']?omni-mem-mcp["']?\]\s*$''', text)
                    self.assertEqual(len(sections), 2)
                    section = sections[1].split('\n[', 1)[0]
                    self.assertRegex(section, r'(?m)^command\s*=\s*\S+')
                    self.assertIn('omni_mem_mcp.py', section)
                    self.assertIn('--agent', section)
                    self.assertIn('codex', section)
                    continue
                data = self.read_json(path)
                key = 'mcp' if client == 'opencode' else 'mcpServers'
                self.assertEqual(data['theme'], 'example')
                self.assertEqual(data[key]['example'], json.loads(originals[path])[key]['example'])
                entry = data[key][SERVER]
                if client == 'opencode':
                    self.assertEqual(entry['type'], 'local')
                    command, *args = entry['command']
                else:
                    command, args = entry['command'], entry['args']
                self.assertTrue(command)
                self.assertTrue(Path(args[0]).samefile(self.scripts / 'omni_mem_mcp.py'))
                self.assertEqual(args[args.index('--agent') + 1], client)

        first = snapshot(self.home)
        self.bootstrap()
        self.assertEqual(snapshot(self.home), first, 'repeat changed links, configs or backups')

    def test_detect_only_codex(self):
        (self.home / '.codex').mkdir()
        self.bootstrap()
        self.assert_link(self.home / '.codex/AGENTS.md', self.repo / 'AGENTS.md')
        self.assertIn(SERVER, (self.home / CLIENTS['codex']).read_text(encoding='utf-8'))
        for name in ('.gemini', '.pi', '.omp', '.config/opencode'):
            self.assertFalse(os.path.lexists(self.home / name), name)

    def test_managed_instructions_and_private_manifest(self):
        config = self.home / CLIENTS['codex']
        config.parent.mkdir()
        config.write_text('model = "local-model-canary"\n', encoding='utf-8')
        entry = config.parent / 'AGENTS.md'
        original = 'Keep my local instructions: private-note-canary'
        entry.write_text(original, encoding='utf-8')
        self.bootstrap('--clients', 'codex')
        self.assertFalse(entry.is_symlink())
        merged = entry.read_text(encoding='utf-8')
        self.assertTrue(merged.startswith(original + '\n' + START + '\n'))
        self.assertIn('~/.omni-mem/AGENTS.md', merged)
        self.assertTrue(merged.endswith('\n' + END + '\n'))
        self.assertEqual(merged.count(START), 1)
        self.assertEqual(merged.count(END), 1)
        self.assertFalse(self.manifest.resolve().is_relative_to(self.repo))
        self.assertFalse(list(self.repo.rglob(self.manifest.name)))
        self.assertEqual(stat.S_IMODE(self.manifest.stat().st_mode), 0o600)
        state = self.read_json(self.manifest)
        self.assertEqual(state['schema_version'], 2)
        self.assertEqual(state['code_root'], str(self.repo))
        self.assertEqual(state['vault_root'], str(self.repo))
        self.assertNotIn('repo', state)
        for path in (entry, config):
            backup = Path(state['paths'][str(path)]['backup'])
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        for body in ('private-note-canary', 'local-model-canary', START, 'omni_mem_mcp.py'):
            self.assertNotIn(body, json.dumps(state))
        before = snapshot(self.home)
        self.bootstrap('--clients', 'codex')
        self.assertEqual(snapshot(self.home), before)

        # Legacy v1 repo manifests remain readable and upgrade cleanly to schema_version 2.
        code_link = self.home / CODE_LINK
        skill_link = self.home / '.agents' / self.skill
        legacy_skill = self.home / '.omni-mem' / self.skill
        v1_paths = {k: dict(v) for k, v in state['paths'].items() if k != str(code_link)}
        v1_paths[str(skill_link)] = {'kind': 'link', 'target': str(legacy_skill)}
        code_link.unlink()
        skill_link.unlink()
        skill_link.symlink_to(legacy_skill)
        v1_manifest = {'repo': str(self.repo), 'paths': v1_paths, 'hooks': state['hooks']}
        self.manifest.write_text(json.dumps(v1_manifest, indent=2) + '\n', encoding='utf-8')
        self.manifest.chmod(0o600)

        self.bootstrap('--uninstall', '--dry-run')
        self.bootstrap('--clients', 'codex')
        upgraded = self.read_json(self.manifest)
        self.assertEqual(upgraded['schema_version'], 2)
        self.assertEqual(upgraded['code_root'], str(self.repo))
        self.assertEqual(upgraded['vault_root'], str(self.repo))
        self.assertNotIn('repo', upgraded)
        self.assert_link(code_link, self.repo)
        self.assertEqual(Path(os.readlink(skill_link)), code_link / self.skill)

    def test_codex_updates_only_managed_values(self):
        config = self.home / CLIENTS['codex']
        config.parent.mkdir()
        old = ('# user settings\nmodel = "example"\n'
               f'[mcp_servers.{SERVER}] # keep\ncommand = "python3"\n'
               'args = ["/old/omni_mem_mcp.py", # script\n'
               '        "--agent", "codex", "--no-telemetry"]\n'
               f'[mcp_servers.{SERVER}.env]\nOTHER = "keep"\n'
               'OMNI_MEM_DOCS_ROOT = "/old/docs" # local\n'
               '[mcp_servers.other.env]\nOMNI_MEM_DOCS_ROOT = "/other/docs"\n')
        config.write_text(old, encoding='utf-8')
        docs = self.home / 'new docs'
        flags = ('--clients', 'codex', '--docs-root', docs)
        self.bootstrap(*flags)
        expected = old.replace('/old/omni_mem_mcp.py', str(self.home / CODE_LINK / 'scripts/omni_mem_mcp.py'))
        self.assertEqual(config.read_text(encoding='utf-8'), expected.replace('/old/docs', str(docs)))
        before = snapshot(self.home)
        self.bootstrap(*flags)
        self.assertEqual(snapshot(self.home), before)

    def test_preflight_rejects_unsafe_instructions_before_any_writes(self):
        entry = self.home / '.codex/AGENTS.md'
        entry.parent.mkdir()
        foreign = self.root / 'foreign.md'
        foreign.write_text('unmanaged', encoding='utf-8')
        block = f'{START}\nold\n{END}\n'
        for text in (START, f'{END}\n{START}\n', block * 2, None):
            with self.subTest(text=text):
                entry.unlink(missing_ok=True)
                if text is None:
                    entry.symlink_to(foreign)
                else:
                    entry.write_text(text, encoding='utf-8')
                before = snapshot(self.root)
                result = self.bootstrap('--clients', 'pi,codex', status=1)
                self.assertIn('foreign symlink' if text is None else 'markers', result.stderr)
                self.assertEqual(snapshot(self.root), before)

    def test_manifest_failure_reverses_writes_and_restores_hooks(self):
        self.seed_clients()
        self.command('git', 'config', '--local', 'core.hooksPath', 'custom-hooks')
        before = snapshot(self.home)
        output = self.command(sys.executable, '-c', '''
import bootstrap, json, sys
from unittest.mock import patch
write = bootstrap.atomic_write
events = []
def fail_manifest(path, *args):
    events.append(str(path))
    if path.name == "bootstrap-manifest.json":
        raise OSError("simulated manifest failure")
    write(path, *args)
with patch.object(bootstrap, "atomic_write", fail_manifest):
    status = bootstrap.main(sys.argv[1:])
print(json.dumps([status, events]))
''', '--repo', self.repo, '--home', self.home, '--clients', 'codex,pi')
        status, events = json.loads(output.splitlines()[-1])
        self.assertEqual(status, 1)
        failed = events.index(str(self.manifest))
        self.assertIn(str(self.home / CLIENTS['pi']), events[:failed])
        self.assertEqual(events[failed + 1:], events[:failed][::-1])
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(self.command('git', 'config', '--local', '--get', 'core.hooksPath').strip(),
                         'custom-hooks')

    def test_uninstall_restores_originals_and_keeps_edits_outside_block(self):
        originals = self.seed_clients()
        entry = self.home / '.codex/AGENTS.md'
        old_block = f'{START}\nold instructions\n{END}'
        original = f'prefix\n{old_block}\nsuffix\n'
        entry.write_text(original, encoding='utf-8')
        self.command('git', 'config', '--local', 'core.hooksPath', 'custom-hooks')
        self.bootstrap('--clients', 'codex,pi', '--install-launchd', '--no-load')
        merged = entry.read_text(encoding='utf-8')
        self.assertNotIn(old_block, merged)
        self.assertIn('~/.omni-mem/AGENTS.md', merged)
        entry.write_text('new\n' + merged + 'later\n', encoding='utf-8')
        self.bootstrap('--uninstall')
        self.assertEqual(entry.read_text(encoding='utf-8'), 'new\n' + original + 'later\n')
        for path, original in originals.items():
            self.assertEqual(path.read_text(encoding='utf-8'), original)
        for path in (self.manifest, self.home / CODE_LINK, self.home / '.omni-mem',
                     self.home / '.agents' / self.skill, self.home / '.pi/agent/AGENTS.md',
                     self.home / 'Library/LaunchAgents/local.omni-mem.weekly-check.plist'):
            self.assertFalse(os.path.lexists(path), path)
        self.assertEqual(self.command('git', 'config', '--local', '--get', 'core.hooksPath').strip(),
                         'custom-hooks')

    def test_uninstall_reports_only_conflicts_and_allows_retry(self):
        entry = self.home / '.codex/AGENTS.md'
        entry.parent.mkdir()
        entry.write_text('original', encoding='utf-8')
        config = self.home / CLIENTS['codex']
        self.bootstrap('--clients', 'codex,pi')
        installed = {path: path.read_text(encoding='utf-8') for path in (entry, config)}
        edited = {entry: installed[entry].replace(END, 'private edit\n' + END),
                  config: installed[config] + '# private edit\n'}
        for path, text in edited.items():
            path.write_text(text, encoding='utf-8')
        result = self.bootstrap('--uninstall', status=1)
        self.assertNotIn('private edit', result.stdout + result.stderr)
        self.assertEqual(set(self.read_json(self.manifest)['paths']), {str(entry), str(config)})
        self.assertFalse(os.path.lexists(self.home / CLIENTS['pi']))
        for path, text in edited.items():
            self.assertRegex(result.stderr, r'\[conflict\].*' + re.escape(str(path)))
            self.assertEqual(path.read_text(encoding='utf-8'), text)
            path.write_text(installed[path], encoding='utf-8')
        self.bootstrap('--uninstall')
        self.assertEqual(entry.read_text(encoding='utf-8'), 'original')
        self.assertFalse(os.path.lexists(config))
        self.assertFalse(self.manifest.exists())

    def test_render_launch_agents_without_loading(self):
        docs_root = self.home / 'alt-docs'
        self.bootstrap('--docs-root', str(docs_root), '--install-launchd', '--no-load')
        self.assert_weekly_launch_agent(docs_root)

    def test_bootstrap_review_regressions(self):
        # 1) Pre-linked skill directory must not replace repo SKILL.md with a self-symlink.
        skill_dir = self.home / '.agents/skills/omni-mem'
        skill_dir.parent.mkdir(parents=True)
        skill_dir.symlink_to(self.repo / 'skills/omni-mem')
        self.bootstrap()
        repo_skill = self.repo / self.skill
        self.assertFalse(repo_skill.is_symlink())
        self.assertTrue(repo_skill.is_file())

        # 2) Preserves existing MCP user flags (--no-telemetry, enabled=False).
        oc_path = self.home / CLIENTS['opencode']
        oc_path.parent.mkdir(parents=True)
        oc_path.write_text(json.dumps({
            'mcp': {
                SERVER: {
                    'type': 'local',
                    'command': ['/usr/bin/python3', '/old/path/omni_mem_mcp.py', '--agent', 'opencode', '--no-telemetry'],
                    'enabled': False,
                }
            }
        }), encoding='utf-8')
        self.bootstrap('--clients', 'opencode')
        oc_entry = self.read_json(oc_path)['mcp'][SERVER]
        self.assertIn('--no-telemetry', oc_entry['command'])
        self.assertIs(oc_entry['enabled'], False)

        # 3) Refuses to modify or back up config containing inline credentials.
        pi_path = self.home / CLIENTS['pi']
        pi_path.parent.mkdir(parents=True)
        fake_tok = 'ghp_' + 'Xy89zQ' * 6
        pi_path.write_text(json.dumps({'mcpServers': {'other': {'env': {'TOKEN': fake_tok}}}}), encoding='utf-8')
        manifest_before = self.manifest.read_bytes()
        proc = self.bootstrap('--clients', 'pi', status=1)
        self.assertEqual(self.manifest.read_bytes(), manifest_before)
        self.assertNotIn(fake_tok.encode(), manifest_before)
        self.assertNotIn(fake_tok, proc.stdout + proc.stderr)
        self.assertEqual(list(pi_path.parent.glob('mcp.json.bak.*')), [])

        # 4) Rejects stale Codex MCP table pointing to missing checkout.
        codex_path = self.home / CLIENTS['codex']
        codex_path.parent.mkdir(parents=True)
        codex_path.write_text(
            f'[mcp_servers.{SERVER}]\ncommand = "/usr/bin/python3"\nargs = ["/nonexistent/omni_mem_mcp.py"]\n',
            encoding='utf-8',
        )
        proc2 = subprocess.run(
            [sys.executable, 'bootstrap.py', '--repo', str(self.repo), '--home', str(self.home), '--clients', 'codex'],
            cwd=self.scripts, env=self.env, capture_output=True, encoding='utf-8', timeout=15, stdin=subprocess.DEVNULL,
        )
        self.assertNotEqual(proc2.returncode, 0)


class SeparatedInstallation(Sandbox):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.repo)
        self.code_root = self.root / 'omni-mem'
        self.scripts = self.code_root / 'scripts'
        self.scripts.mkdir(parents=True)
        for name in ('omni_mem_core.py', 'omni_mem_mcp.py', 'weekly-check.py',
                     'bootstrap.py', 'secret-guard.py', 'doctor.py'):
            shutil.copy2(SCRIPTS / name, self.scripts)
        templates = self.scripts / 'launchd'
        templates.mkdir()
        shutil.copy2(SCRIPTS / 'launchd/local.omni-mem.weekly-check.plist.template', templates)
        shutil.copytree(SCRIPTS.parent / '.githooks', self.code_root / '.githooks')
        self.skill = Path('skills/omni-mem/SKILL.md')
        (self.code_root / self.skill).parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS.parent / self.skill, self.code_root / self.skill)
        shutil.copytree(SCRIPTS.parent / 'templates/vault', self.code_root / 'templates/vault')
        self.vault = self.root / 'omni-mem-vault'
        tools = self.root / 'bin'
        tools.mkdir()
        (tools / 'git').symlink_to(shutil.which('git'))
        (tools / 'python3').symlink_to(sys.executable)
        self.env['PATH'] = str(tools)
        self.code_link = self.home / CODE_LINK
        self.vault_link = self.home / '.omni-mem'
        self.skills = self.home / '.gemini/config/skills.json'
        self.manifest = self.home / '.config/omni-mem/bootstrap-manifest.json'

    def git(self, repo, *args, check=True):
        result = subprocess.run(
            ['git', '-C', str(repo), *args], cwd=self.scripts, env=self.env,
            capture_output=True, encoding='utf-8', timeout=15, stdin=subprocess.DEVNULL,
        )
        if check:
            self.assertEqual(result.returncode, 0, f'{args!r}\n{result.stdout}\n{result.stderr}')
        return result

    def run_bootstrap(self, *flags, status=0):
        result = subprocess.run(
            [sys.executable, str(self.scripts / 'bootstrap.py'), '--home', str(self.home), *flags],
            cwd=self.scripts, env=self.env, capture_output=True, encoding='utf-8',
            timeout=15, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        return result


class SeparatedBootstrap(SeparatedInstallation):

    def test_separated_init_vault_install_repeat_and_uninstall(self):
        self.vault.mkdir()
        self.git(self.vault, 'init')
        existing_profile = '# My Existing Profile\n\nKeep this untouched.\n'
        (self.vault / 'profile.md').write_text(existing_profile, encoding='utf-8')
        originals = self.seed_clients()
        docs_root = self.home / 'separated-docs'

        flags = (
            '--code-root', str(self.code_root),
            '--vault', str(self.vault),
            '--init-vault',
            '--docs-root', str(docs_root),
            '--install-launchd', '--no-load',
        )
        home_before = snapshot(self.home)
        vault_before = snapshot(self.vault)
        self.run_bootstrap(*flags, '--dry-run')
        self.assertEqual(snapshot(self.home), home_before)
        self.assertEqual(snapshot(self.vault), vault_before)

        self.run_bootstrap(*flags)

        self.assertEqual((self.vault / 'profile.md').read_text(encoding='utf-8'), existing_profile)
        template_root = self.code_root / 'templates/vault'
        for rel in (
            '.gitignore', 'AGENTS.md', 'ledger.md', 'inbox.md',
            'playbooks/README.md',
            'archive/inbox-archive.md', 'archive/ledger-archive.md', 'archive/retired-rules.md',
            'archive/changelog/.gitkeep', 'weekly/.gitkeep',
        ):
            self.assertEqual((self.vault / rel).read_bytes(), (template_root / rel).read_bytes(), rel)
        self.assertFalse(os.path.lexists(self.vault / 'scripts'))
        self.assertFalse(os.path.lexists(self.vault / '.githooks'))

        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, self.vault)
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(),
            str(self.code_link / '.githooks'),
        )
        installed_skill = self.home / '.agents' / self.skill
        self.assertEqual(Path(os.readlink(installed_skill)), self.code_link / self.skill)
        self.assert_link(installed_skill, self.code_root / self.skill)

        state = self.read_json(self.manifest)
        self.assertEqual(state['schema_version'], 2)
        self.assertEqual(state['code_root'], str(self.code_root))
        self.assertEqual(state['vault_root'], str(self.vault))
        self.assertNotIn('repo', state)
        self.assertFalse(self.manifest.resolve().is_relative_to(self.code_root))
        self.assertFalse(self.manifest.resolve().is_relative_to(self.vault))

        expected_script = str(self.code_link / 'scripts/omni_mem_mcp.py')
        for client, relative in CLIENTS.items():
            with self.subTest(client=client):
                path = self.home / relative
                entry = path.parent / 'AGENTS.md'
                self.assertEqual(Path(os.readlink(entry)), self.vault_link / 'AGENTS.md')
                self.assert_link(entry, self.vault / 'AGENTS.md')
                if client == 'codex':
                    text = path.read_text(encoding='utf-8')
                    self.assertIn(expected_script, text)
                    self.assertIn(str(docs_root), text)
                    continue
                data = self.read_json(path)
                key = 'mcp' if client == 'opencode' else 'mcpServers'
                cfg = data[key][SERVER]
                script_arg = cfg['command'][1] if client == 'opencode' else cfg['args'][0]
                self.assertEqual(script_arg, expected_script)
                self.assertTrue(Path(script_arg).samefile(self.code_root / 'scripts/omni_mem_mcp.py'))

        self.assert_weekly_launch_agent(docs_root, code_root=self.code_root, vault_root=self.vault)

        home_after = snapshot(self.home)
        vault_after = snapshot(self.vault)
        self.run_bootstrap(*flags)
        self.assertEqual(snapshot(self.home), home_after)
        self.assertEqual(snapshot(self.vault), vault_after)

        self.run_bootstrap(
            '--code-root', str(self.code_root), '--vault', str(self.vault),
            '--init-vault', '--uninstall', status=1,
        )

        self.run_bootstrap('--code-root', str(self.code_root), '--vault', str(self.vault), '--uninstall')
        for path, original in originals.items():
            self.assertEqual(path.read_text(encoding='utf-8'), original)
        for path in (
            self.manifest, self.code_link, self.vault_link, installed_skill, self.skills,
            self.home / 'Library/LaunchAgents/local.omni-mem.weekly-check.plist',
            *(self.home / rel for rel in (
                '.gemini/config/AGENTS.md', '.codex/AGENTS.md', '.pi/agent/AGENTS.md',
                '.omp/agent/AGENTS.md', '.config/opencode/AGENTS.md',
            )),
        ):
            self.assertFalse(os.path.lexists(path), path)
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath', check=False).returncode, 1,
        )
        self.assertEqual((self.vault / 'profile.md').read_text(encoding='utf-8'), existing_profile)
        self.assertTrue((self.vault / 'AGENTS.md').is_file())

    def test_init_vault_creates_missing_vault_directory(self):
        self.assertFalse(self.vault.exists())
        flags = ('--code-root', str(self.code_root), '--vault', str(self.vault), '--init-vault')
        self.run_bootstrap(*flags, '--dry-run')
        self.assertFalse(self.vault.exists())
        self.assertFalse(os.path.lexists(self.code_link))
        self.assertFalse(os.path.lexists(self.vault_link))

        self.run_bootstrap(*flags)
        self.assertTrue(self.vault.is_dir())
        self.assertTrue((self.vault / 'AGENTS.md').is_file())
        self.assertTrue((self.vault / 'profile.md').is_file())
        self.assertTrue((self.vault / 'playbooks/README.md').is_file())
        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, self.vault)
        self.assertNotIn('hooks', self.read_json(self.manifest))

    def test_migrate_from_legacy_links_and_mcp_configs(self):
        old_repo = self.root / 'legacy-omni-mem'
        (old_repo / 'scripts').mkdir(parents=True)
        shutil.copy2(SCRIPTS / 'omni_mem_mcp.py', old_repo / 'scripts/omni_mem_mcp.py')
        (old_repo / self.skill).parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS.parent / self.skill, old_repo / self.skill)
        (old_repo / 'AGENTS.md').write_text('# Legacy Vault\n', encoding='utf-8')

        self.vault.mkdir()
        self.git(self.vault, 'init')
        (self.vault / 'AGENTS.md').write_text('# Separated Vault\n', encoding='utf-8')

        self.vault_link.symlink_to(old_repo)
        installed_skill = self.home / '.agents' / self.skill
        installed_skill.parent.mkdir(parents=True)
        installed_skill.symlink_to(self.vault_link / self.skill)

        legacy_script = str(self.vault_link / 'scripts/omni_mem_mcp.py')
        codex_cfg = self.home / CLIENTS['codex']
        codex_cfg.parent.mkdir(parents=True)
        (codex_cfg.parent / 'AGENTS.md').symlink_to(self.vault_link / 'AGENTS.md')
        codex_old = (
            'model = "example"\n'
            f'[mcp_servers.{SERVER}]\n'
            'command = "python3"\n'
            f'args = [{json.dumps(legacy_script)}, "--agent", "codex", "--no-telemetry"]\n'
        )
        codex_cfg.write_text(codex_old, encoding='utf-8')

        pi_cfg = self.home / CLIENTS['pi']
        pi_cfg.parent.mkdir(parents=True)
        (pi_cfg.parent / 'AGENTS.md').symlink_to(old_repo / 'AGENTS.md')
        pi_old = json.dumps({
            'mcpServers': {
                SERVER: {
                    'command': sys.executable,
                    'args': [legacy_script, '--agent', 'pi'],
                }
            }
        })
        pi_cfg.write_text(pi_old, encoding='utf-8')

        ag_cfg = self.home / CLIENTS['antigravity']
        ag_cfg.parent.mkdir(parents=True)
        ag_old = json.dumps({
            'mcpServers': {
                SERVER: {
                    'command': sys.executable,
                    'args': ['~/.omni-mem/scripts/omni_mem_mcp.py', '--agent', 'antigravity'],
                }
            }
        })
        ag_cfg.write_text(ag_old, encoding='utf-8')

        oc_cfg = self.home / CLIENTS['opencode']
        oc_cfg.parent.mkdir(parents=True)
        oc_old = json.dumps({
            'mcp': {
                SERVER: {
                    'type': 'local',
                    'command': [sys.executable, str(old_repo / 'scripts/omni_mem_mcp.py'), '--agent', 'opencode'],
                    'enabled': False,
                }
            }
        })
        oc_cfg.write_text(oc_old, encoding='utf-8')

        before = snapshot(self.home)
        blocked = self.run_bootstrap(
            '--code-root', str(self.code_root),
            '--vault', str(self.vault),
            '--clients', 'codex,pi,antigravity,opencode',
            status=1,
        )
        self.assertIn('foreign symlink', blocked.stderr)
        self.assertEqual(snapshot(self.home), before)

        self.run_bootstrap(
            '--code-root', str(self.code_root),
            '--vault', str(self.vault),
            '--migrate-from', str(old_repo),
            '--clients', 'codex,pi,antigravity,opencode',
        )

        expected_script = str(self.code_link / 'scripts/omni_mem_mcp.py')
        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, self.vault)
        self.assertEqual(Path(os.readlink(installed_skill)), self.code_link / self.skill)
        self.assert_link(installed_skill, self.code_root / self.skill)
        self.assertEqual(Path(os.readlink(pi_cfg.parent / 'AGENTS.md')), self.vault_link / 'AGENTS.md')
        self.assert_link(pi_cfg.parent / 'AGENTS.md', self.vault / 'AGENTS.md')
        self.assert_link(codex_cfg.parent / 'AGENTS.md', self.vault / 'AGENTS.md')
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(),
            str(self.code_link / '.githooks'),
        )

        self.assertEqual(
            codex_cfg.read_text(encoding='utf-8'),
            codex_old.replace(json.dumps(legacy_script), json.dumps(expected_script)),
        )
        self.assertEqual(self.read_json(pi_cfg)['mcpServers'][SERVER]['args'], [expected_script, '--agent', 'pi'])
        self.assertEqual(
            self.read_json(ag_cfg)['mcpServers'][SERVER]['args'],
            [expected_script, '--agent', 'antigravity'],
        )
        oc_entry = self.read_json(oc_cfg)['mcp'][SERVER]
        self.assertEqual(oc_entry['command'][1:], [expected_script, '--agent', 'opencode'])
        self.assertIs(oc_entry['enabled'], False)

        after = snapshot(self.home)
        self.run_bootstrap(
            '--code-root', str(self.code_root),
            '--vault', str(self.vault),
            '--clients', 'codex,pi,antigravity,opencode',
        )
        self.assertEqual(snapshot(self.home), after)

        self.run_bootstrap('--code-root', str(self.code_root), '--vault', str(self.vault), '--uninstall')
        self.assertFalse(os.path.lexists(self.code_link))
        self.assertEqual(Path(os.readlink(self.vault_link)), old_repo)
        self.assertEqual(Path(os.readlink(installed_skill)), self.vault_link / self.skill)
        self.assertEqual(Path(os.readlink(pi_cfg.parent / 'AGENTS.md')), old_repo / 'AGENTS.md')
        self.assertEqual(codex_cfg.read_text(encoding='utf-8'), codex_old)
        self.assertEqual(pi_cfg.read_text(encoding='utf-8'), pi_old)
        self.assertEqual(ag_cfg.read_text(encoding='utf-8'), ag_old)
        self.assertEqual(oc_cfg.read_text(encoding='utf-8'), oc_old)
        self.assertFalse(os.path.lexists(self.manifest))

    def test_migrate_from_v1_manifest(self):
        old_repo = self.root / 'legacy-omni-mem'
        (old_repo / 'scripts').mkdir(parents=True)
        shutil.copy2(SCRIPTS / 'omni_mem_mcp.py', old_repo / 'scripts/omni_mem_mcp.py')
        (old_repo / self.skill).parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS.parent / self.skill, old_repo / self.skill)
        (old_repo / 'AGENTS.md').write_text('# Legacy Vault\n', encoding='utf-8')

        self.vault.mkdir()
        self.git(self.vault, 'init')
        self.git(self.vault, 'config', '--local', 'core.hooksPath', '.githooks')
        (self.vault / 'AGENTS.md').write_text('# Separated Vault\n', encoding='utf-8')

        self.vault_link.symlink_to(old_repo)
        installed_skill = self.home / '.agents' / self.skill
        installed_skill.parent.mkdir(parents=True)
        installed_skill.symlink_to(self.vault_link / self.skill)

        legacy_script = str(self.vault_link / 'scripts/omni_mem_mcp.py')
        codex_cfg = self.home / CLIENTS['codex']
        codex_cfg.parent.mkdir(parents=True)
        (codex_cfg.parent / 'AGENTS.md').symlink_to(self.vault_link / 'AGENTS.md')
        codex_text = (
            f'[mcp_servers.{SERVER}]\n'
            'command = "python3"\n'
            f'args = [{json.dumps(legacy_script)}, "--agent", "codex"]\n'
        )
        codex_cfg.write_text(codex_text, encoding='utf-8')

        v1_manifest = {
            'repo': str(old_repo),
            'hooks': None,
            'paths': {
                str(self.vault_link): {'kind': 'link', 'target': str(old_repo)},
                str(installed_skill): {'kind': 'link', 'target': str(self.vault_link / self.skill)},
                str(codex_cfg.parent / 'AGENTS.md'): {'kind': 'link', 'target': str(self.vault_link / 'AGENTS.md')},
                str(codex_cfg): {'kind': 'file', 'hash': hashlib.sha256(codex_text.encode()).hexdigest()},
            },
        }
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps(v1_manifest, indent=2) + '\n', encoding='utf-8')
        self.manifest.chmod(0o600)

        before = snapshot(self.home)
        blocked = self.run_bootstrap(
            '--code-root', str(self.code_root), '--vault', str(self.vault), '--clients', 'codex', status=1,
        )
        self.assertIn('different checkout', blocked.stderr)
        self.assertEqual(snapshot(self.home), before)

        self.run_bootstrap(
            '--code-root', str(self.code_root), '--vault', str(self.vault),
            '--migrate-from', str(old_repo), '--clients', 'codex',
        )
        state = self.read_json(self.manifest)
        self.assertEqual(state['schema_version'], 2)
        self.assertEqual(state['code_root'], str(self.code_root))
        self.assertEqual(state['vault_root'], str(self.vault))
        self.assertNotIn('repo', state)
        self.assertEqual(state['hooks'], '.githooks')
        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, self.vault)
        self.assertEqual(Path(os.readlink(installed_skill)), self.code_link / self.skill)
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(),
            str(self.code_link / '.githooks'),
        )
        expected_script = str(self.code_link / 'scripts/omni_mem_mcp.py')
        self.assertIn(expected_script, codex_cfg.read_text(encoding='utf-8'))
        self.assertNotIn(legacy_script, codex_cfg.read_text(encoding='utf-8'))

    def test_legacy_repo_flag_compatibility(self):
        # 1) --repo pointing to a pure vault defaults code_root to the script's code checkout.
        self.vault.mkdir()
        self.git(self.vault, 'init')
        (self.vault / 'AGENTS.md').write_text('# Pure Vault\n', encoding='utf-8')
        (self.home / '.pi/agent').mkdir(parents=True)

        self.run_bootstrap('--repo', str(self.vault), '--clients', 'pi')
        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, self.vault)
        state = self.read_json(self.manifest)
        self.assertEqual(state['schema_version'], 2)
        self.assertEqual(state['code_root'], str(self.code_root))
        self.assertEqual(state['vault_root'], str(self.vault))
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(),
            str(self.code_link / '.githooks'),
        )
        pi_cfg = self.home / CLIENTS['pi']
        pi_script = self.read_json(pi_cfg)['mcpServers'][SERVER]['args'][0]
        self.assertEqual(pi_script, str(self.code_link / 'scripts/omni_mem_mcp.py'))
        self.assertTrue(Path(pi_script).samefile(self.code_root / 'scripts/omni_mem_mcp.py'))
        self.assert_link(self.home / '.pi/agent/AGENTS.md', self.vault / 'AGENTS.md')

        self.run_bootstrap('--repo', str(self.vault), '--uninstall')
        self.assertFalse(os.path.lexists(self.manifest))
        self.assertEqual(
            self.git(self.vault, 'config', '--local', '--get', 'core.hooksPath', check=False).returncode, 1,
        )

        # 2) --repo pointing to a legacy unified checkout keeps code_root == vault_root and relative .githooks.
        unified = self.root / 'unified-omni-mem'
        (unified / 'scripts').mkdir(parents=True)
        for name in ('omni_mem_mcp.py', 'secret-guard.py'):
            shutil.copy2(SCRIPTS / name, unified / 'scripts' / name)
        shutil.copytree(self.code_root / '.githooks', unified / '.githooks')
        (unified / self.skill).parent.mkdir(parents=True)
        shutil.copy2(self.code_root / self.skill, unified / self.skill)
        (unified / 'AGENTS.md').write_text('# Unified Repo\n', encoding='utf-8')
        self.git(unified, 'init')

        self.run_bootstrap('--repo', str(unified), '--clients', 'pi')
        self.assert_link(self.code_link, unified)
        self.assert_link(self.vault_link, unified)
        unified_state = self.read_json(self.manifest)
        self.assertEqual(unified_state['schema_version'], 2)
        self.assertEqual(unified_state['code_root'], str(unified))
        self.assertEqual(unified_state['vault_root'], str(unified))
        self.assertEqual(self.git(unified, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(), '.githooks')
        self.assert_link(self.home / '.agents' / self.skill, unified / self.skill)
        unified_script = self.read_json(pi_cfg)['mcpServers'][SERVER]['args'][0]
        self.assertEqual(unified_script, str(self.code_link / 'scripts/omni_mem_mcp.py'))
        self.assertTrue(Path(unified_script).samefile(unified / 'scripts/omni_mem_mcp.py'))
        self.assert_link(self.home / '.pi/agent/AGENTS.md', unified / 'AGENTS.md')

        self.run_bootstrap('--repo', str(unified), '--uninstall')
        self.assertFalse(os.path.lexists(self.manifest))
        self.assertFalse(os.path.lexists(self.code_link))
        self.assertFalse(os.path.lexists(self.vault_link))
        self.assertEqual(
            self.git(unified, 'config', '--local', '--get', 'core.hooksPath', check=False).returncode, 1,
        )

        # 3) Explicit --code-root overrides unified auto-detection when paired with --repo.
        self.run_bootstrap('--repo', str(unified), '--code-root', str(self.code_root), '--clients', 'pi')
        self.assert_link(self.code_link, self.code_root)
        self.assert_link(self.vault_link, unified)
        self.assertEqual(
            self.git(unified, 'config', '--local', '--get', 'core.hooksPath').stdout.strip(),
            str(self.code_link / '.githooks'),
        )
        self.run_bootstrap('--repo', str(unified), '--code-root', str(self.code_root), '--uninstall')
        self.assertFalse(os.path.lexists(self.manifest))


if __name__ == '__main__':
    unittest.main()
