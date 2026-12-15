"""Doctor CLI and real stdio checks against a disposable client installation."""

import json
import os
import shutil
import subprocess
import sys
import unittest

if __package__:
    from .test_bootstrap_and_paths import (
        CLIENTS, SERVER, SCRIPTS, Installation, SeparatedInstallation, snapshot,
    )
else:
    from test_bootstrap_and_paths import (
        CLIENTS, SERVER, SCRIPTS, Installation, SeparatedInstallation, snapshot,
    )


class Doctor(Installation):
    def setUp(self):
        super().setUp()
        shutil.copy2(SCRIPTS / 'doctor.py', self.scripts)
        # Exercise both managed instructions (Codex) and an installed link (Pi).
        (self.home / '.codex').mkdir()
        (self.home / '.codex/AGENTS.md').write_text('Local rules\n', encoding='utf-8')
        self.bootstrap('--clients', 'codex,pi')

    def doctor(self, status, clients='codex,pi'):
        result = subprocess.run(
            [sys.executable, 'doctor.py', '--root', self.repo, '--home', self.home,
             '--clients', clients, '--json'], cwd=self.scripts, env=self.env,
            capture_output=True, encoding='utf-8', timeout=15, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('PrivateProjectCanary', result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertIsInstance(report['warnings'], list)
        self.assertIsInstance(report['errors'], list)
        self.assertEqual(bool(report['errors']), status != 0)
        return report

    def test_healthy_installation(self):
        self.assertEqual(self.doctor(0)['warnings'], [])

    def test_advisory_and_stdio_are_read_only_and_private(self):
        # The raw stale-project advisory contains the key; only a count may escape.
        (self.repo / 'ledger.md').write_text(
            '| PrivateProjectCanary | work | index | active | review | 2000-01-01 |\n',
            encoding='utf-8')
        (self.repo / 'profile.md').write_text('# PrivateProjectCanary\n', encoding='utf-8')
        before = snapshot(self.root)
        report = self.doctor(0)
        self.assertIn('vault:', '\n'.join(report['warnings']))
        self.assertFalse(os.path.lexists(self.repo / 'telemetry'))
        self.assertEqual(snapshot(self.root), before)

    def test_missing_required_carrier(self):
        (self.repo / 'inbox.md').unlink()
        self.assertIn('inbox.md', '\n'.join(self.doctor(1)['errors']))

    def test_unsafe_profile_fails_vault_and_stdio_get_profile(self):
        profile = self.repo / 'profile.md'
        outside = self.root / 'outside.md'
        outside.write_text('PrivateProjectCanary', encoding='utf-8')
        profile.unlink()
        profile.symlink_to(outside)
        errors = '\n'.join(self.doctor(1)['errors'])
        self.assertIn('profile.md', errors)
        self.assertIn('MCP stdio', errors)
        self.assertIn('get_profile', errors)

    def test_broken_or_foreign_installation_links(self):
        foreign = self.root / 'other vault'
        (foreign / self.skill).parent.mkdir(parents=True)
        (foreign / self.skill).write_text('other skill', encoding='utf-8')
        for link, target, label in ((self.home / '.omni-mem', foreign, '~/.omni-mem'),
                                    (self.home / '.agents' / self.skill, foreign / self.skill, 'shared Skill')):
            original = os.readlink(link)
            for replacement in (self.root / 'missing', target):
                with self.subTest(link=link, replacement=replacement):
                    link.unlink()
                    link.symlink_to(replacement)
                    self.assertIn(label, '\n'.join(self.doctor(1)['errors']))
            link.unlink()
            link.symlink_to(original)

    def test_bad_interpreter_or_script_is_a_client_error(self):
        config = self.home / CLIENTS['pi']
        original = config.read_text(encoding='utf-8')
        foreign = self.root / 'omni_mem_mcp.py'
        foreign.write_text('raise SystemExit(1)\n', encoding='utf-8')
        for command, script in ((str(self.root / 'missing/python3'), None),
                                ('git', None), (None, 'omni_mem_mcp.py'),
                                (None, str(self.root / 'missing/omni_mem_mcp.py')),
                                (None, str(foreign))):
            with self.subTest(command=command, script=script):
                data = json.loads(original)
                server = data['mcpServers'][SERVER]
                if command:
                    server['command'] = command
                if script:
                    server['args'][0] = script
                config.write_text(json.dumps(data), encoding='utf-8')
                errors = self.doctor(1)['errors']
                self.assertEqual(len(errors), 1)
                self.assertIn('pi: invalid MCP', errors[0])

    def test_invalid_client_selection(self):
        self.doctor(2, clients='codex,unknown')

    def test_missing_git_runtime(self):
        self.env['PATH'] = str(self.home)
        self.doctor(2)


class SeparatedDoctor(SeparatedInstallation):
    def setUp(self):
        super().setUp()
        self.vault.mkdir()
        self.git(self.vault, 'init')
        # Exercise both managed instructions (Codex) and an installed link (Pi).
        (self.home / '.codex').mkdir()
        (self.home / '.codex/AGENTS.md').write_text('Local rules\n', encoding='utf-8')
        self.run_bootstrap(
            '--code-root', str(self.code_root),
            '--vault', str(self.vault),
            '--init-vault',
            '--clients', 'codex,pi',
        )

    def doctor(self, status, clients='codex,pi'):
        result = subprocess.run(
            [sys.executable, str(self.scripts / 'doctor.py'),
             '--code-root', str(self.code_root),
             '--root', str(self.vault),
             '--home', str(self.home),
             '--clients', clients, '--json'],
            cwd=self.scripts, env=self.env,
            capture_output=True, encoding='utf-8', timeout=15, stdin=subprocess.DEVNULL,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('PrivateProjectCanary', result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertIsInstance(report['warnings'], list)
        self.assertIsInstance(report['errors'], list)
        self.assertEqual(bool(report['errors']), status != 0)
        return report

    def test_healthy_separated_installation(self):
        before = snapshot(self.root)
        report = self.doctor(0)
        self.assertEqual(report['warnings'], [])
        self.assertEqual(report['errors'], [])
        self.assertFalse(os.path.lexists(self.vault / 'telemetry'))
        self.assertFalse(os.path.lexists(self.code_root / 'telemetry'))
        self.assertEqual(snapshot(self.root), before)

    def test_validates_code_link_and_skill_point_to_code_root(self):
        original_code_link = os.readlink(self.code_link)
        for replacement in (self.root / 'missing', self.vault):
            with self.subTest(code_link=replacement):
                self.code_link.unlink()
                self.code_link.symlink_to(replacement)
                errors = '\n'.join(self.doctor(1)['errors'])
                self.assertIn('~/.local/share/omni-mem', errors)
        self.code_link.unlink()
        self.code_link.symlink_to(original_code_link)

        self.code_link.unlink()
        missing_report = self.doctor(1)
        self.assertIn('~/.local/share/omni-mem: not installed', '\n'.join(missing_report['warnings']))
        self.code_link.symlink_to(original_code_link)

        skill_link = self.home / '.agents' / self.skill
        original_skill = os.readlink(skill_link)
        vault_skill = self.vault / self.skill
        vault_skill.parent.mkdir(parents=True)
        vault_skill.write_text('# Wrong Vault Skill\n', encoding='utf-8')
        try:
            for replacement in (self.root / 'missing', vault_skill):
                with self.subTest(skill=replacement):
                    skill_link.unlink()
                    skill_link.symlink_to(replacement)
                    errors = '\n'.join(self.doctor(1)['errors'])
                    self.assertIn('shared Skill', errors)
        finally:
            skill_link.unlink()
            skill_link.symlink_to(original_skill)
            shutil.rmtree(self.vault / 'skills')
        self.assertEqual(self.doctor(0)['warnings'], [])

    def test_validates_external_hooks_path(self):
        self.git(self.vault, 'config', '--local', 'core.hooksPath', '.githooks')
        self.assertIn('core.hooksPath', '\n'.join(self.doctor(1)['errors']))

        leftover = self.vault / '.githooks'
        leftover.mkdir()
        (leftover / 'pre-commit').write_text('#!/bin/sh\n', encoding='utf-8')
        try:
            report = self.doctor(1)
            self.assertIn('core.hooksPath', '\n'.join(report['errors']))
            self.assertIn(
                'vault: separated vault still contains scripts/ or .githooks/',
                report['warnings'],
            )
        finally:
            shutil.rmtree(leftover)

        self.git(self.vault, 'config', '--local', '--unset', 'core.hooksPath')
        report = self.doctor(0)
        self.assertIn('core.hooksPath: not configured locally', '\n'.join(report['warnings']))

        self.git(self.vault, 'config', '--local', 'core.hooksPath', str(self.code_root / '.githooks'))
        self.assertEqual(self.doctor(0)['warnings'], [])

    def test_validates_client_agents_and_mcp_targets(self):
        pi_agents = self.home / '.pi/agent/AGENTS.md'
        original_agents = os.readlink(pi_agents)
        code_agents = self.code_root / 'AGENTS.md'
        code_agents.write_text('# Wrong Code AGENTS\n', encoding='utf-8')
        try:
            pi_agents.unlink()
            pi_agents.symlink_to(code_agents)
            errors = '\n'.join(self.doctor(1)['errors'])
            self.assertIn('pi: missing or incorrect AGENTS.md', errors)
        finally:
            pi_agents.unlink()
            pi_agents.symlink_to(original_agents)
            code_agents.unlink()

        vault_scripts = self.vault / 'scripts'
        vault_scripts.mkdir()
        vault_script = vault_scripts / 'omni_mem_mcp.py'
        shutil.copy2(SCRIPTS / 'omni_mem_mcp.py', vault_script)
        pi_cfg = self.home / CLIENTS['pi']
        codex_cfg = self.home / CLIENTS['codex']
        pi_original = pi_cfg.read_text(encoding='utf-8')
        codex_original = codex_cfg.read_text(encoding='utf-8')
        legacy_script = str(self.vault_link / 'scripts/omni_mem_mcp.py')
        code_script = str(self.code_link / 'scripts/omni_mem_mcp.py')
        self.assertIn(code_script, codex_original)
        try:
            pi_data = json.loads(pi_original)
            pi_data['mcpServers'][SERVER]['args'][0] = legacy_script
            pi_cfg.write_text(json.dumps(pi_data), encoding='utf-8')
            codex_cfg.write_text(codex_original.replace(code_script, legacy_script), encoding='utf-8')
            errors = '\n'.join(self.doctor(1)['errors'])
            self.assertIn('pi: invalid MCP', errors)
            self.assertIn('codex: invalid MCP', errors)
        finally:
            pi_cfg.write_text(pi_original, encoding='utf-8')
            codex_cfg.write_text(codex_original, encoding='utf-8')
            shutil.rmtree(vault_scripts)
        self.assertEqual(self.doctor(0)['warnings'], [])

    def test_warns_on_leftover_scripts_or_githooks_in_separated_vault(self):
        for leftover_name in ('scripts', '.githooks'):
            with self.subTest(leftover=leftover_name):
                leftover = self.vault / leftover_name
                leftover.mkdir()
                try:
                    report = self.doctor(0)
                    self.assertEqual(report['errors'], [])
                    self.assertIn(
                        'vault: separated vault still contains scripts/ or .githooks/',
                        report['warnings'],
                    )
                finally:
                    leftover.rmdir()
        self.assertEqual(self.doctor(0)['warnings'], [])


if __name__ == '__main__':
    unittest.main()
