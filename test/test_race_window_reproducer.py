# SPDX-License-Identifier: Apache-2.0
"""The public race-window wrapper accepts every documented engine/profile pair."""
import ast
import os
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'experiments/race_window/reproduce.sh'


def wrapper_freeze(hardware_profile, engine):
    """Evaluate the actual wrapper declaration without Docker or DUT execution."""
    body = SCRIPT.read_text().split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
    declarations = [node.value for node in ast.parse(body).body
                    if isinstance(node, ast.Assign) and
                    any(isinstance(target, ast.Name) and target.id == 'freeze'
                        for target in node.targets)]
    if len(declarations) != 1:
        raise AssertionError('Expected one pre-execution freeze declaration')
    scope = dict(hardware_profile=hardware_profile, engine=engine,
        datetime=datetime, timezone=timezone, plan=Path('plan.json'),
        source=Path('experiments/race_window'), output=Path('build/new'),
        source_manifest=lambda *_: {}, inputs={}, sha=lambda _: '0' * 64,
        dependencies={'checker_sha256': '0' * 64, 'checker_source_sha256': {}},
        os=type('Environment', (), {'environ': {'RACE_WINDOW_RUNTIME': 'sha256:' + '1' * 64,
                                             'RACE_WINDOW_KERNEL_VOLUME': 'test-kernel'}}))
    return eval(compile(ast.Expression(declarations[0]), str(SCRIPT), 'eval'), scope)


class RaceWindowPreflightTests(unittest.TestCase):
    def run_preflight(self, *selection):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            binding = folder / 'wrong-name.json'
            binding.write_text('{}')
            marker = folder / 'docker-called'
            docker = folder / 'docker'
            docker.write_text('#!/bin/sh\nprintf called > "$DOCKER_MARKER"\nexit 99\n')
            docker.chmod(0o755)
            args = ['bash', str(SCRIPT), '--runtime-image', 'sha256:preflight-only',
                    '--kernel-volume', 'preflight-only', '--artifacts', str(folder),
                    '--dependency-binding', str(binding), '--output', 'build/preflight-unused',
                    *selection]
            env = dict(os.environ, PATH=str(folder) + os.pathsep + os.environ['PATH'],
                       DOCKER_MARKER=str(marker))
            result = subprocess.run(args, cwd=ROOT, env=env, text=True,
                                    capture_output=True, timeout=10)
            self.assertFalse(marker.exists(), result.stdout + result.stderr)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            return result.stderr

    def test_documented_pairs_reach_dependency_validation(self):
        for profile, engine in (('legacy-v1', 0), ('flex-v2', 0), ('flex-v2', 1),
                                ('flex-v3', 0), ('flex-v3', 1)):
            with self.subTest(profile=profile, engine=engine):
                error = self.run_preflight('--hardware-profile', profile, '--engine', str(engine))
                self.assertIn('Dependency binding must be', error)
                self.assertNotIn('Invalid hardware profile/engine', error)

    def test_invalid_pairs_fail_before_dependency_validation(self):
        for profile, engine in (('legacy-v1', '1'), ('flex-v3', '-1'), ('flex-v3', '2'),
                                ('unknown', '0'), ('flex-v3', 'true')):
            with self.subTest(profile=profile, engine=engine):
                error = self.run_preflight('--hardware-profile', profile, '--engine', engine)
                self.assertIn('Invalid hardware profile/engine', error)
                self.assertNotIn('Dependency binding must be', error)

    def test_default_remains_legacy_engine_zero(self):
        self.assertIn('Dependency binding must be', self.run_preflight())

    def test_wrapper_freeze_has_independently_auditable_routes(self):
        from experiments.linux_integration.audit import interface
        for profile, engine in (('legacy-v1', 0), ('flex-v2', 0), ('flex-v2', 1),
                                ('flex-v3', 0), ('flex-v3', 1)):
            with self.subTest(profile=profile, engine=engine):
                frozen = wrapper_freeze(profile, engine)
                hardware = interface(frozen)
                self.assertEqual((hardware['name'], hardware['engine']), (profile, engine))
                if profile == 'flex-v3':
                    self.assertEqual(hardware['mapping'], ((2, 0, 5, 3), (6, 4, 1, 7))[engine])
                    self.assertEqual(hardware['writable_mask'], 4)

    def test_runner_rejects_missing_or_changed_frozen_routes_before_execution(self):
        from experiments.race_window.run import validate_frozen_profile
        for engine in (0, 1):
            frozen = wrapper_freeze('flex-v3', engine)
            validate_frozen_profile(frozen, 'flex-v3', engine)
            mutations = [('pin_mapping', None), ('writable_mask', None),
                         ('pin_mapping', [0, 1, 2, 3]), ('writable_mask', 15)]
            for field, value in mutations:
                with self.subTest(engine=engine, field=field, value=value):
                    changed = dict(frozen)
                    if value is None:
                        del changed[field]
                    else:
                        changed[field] = value
                    with self.assertRaisesRegex(ValueError, 'pin routing differs'):
                        validate_frozen_profile(changed, 'flex-v3', engine)
            with self.assertRaisesRegex(ValueError, 'profile/engine differs'):
                validate_frozen_profile(frozen, 'flex-v3', 1-engine)

    def test_older_profiles_keep_their_existing_freeze_contract(self):
        from experiments.race_window.run import validate_frozen_profile
        for profile, engine in (('legacy-v1', 0), ('flex-v2', 0), ('flex-v2', 1)):
            frozen = wrapper_freeze(profile, engine)
            self.assertNotIn('pin_mapping', frozen)
            self.assertNotIn('writable_mask', frozen)
            validate_frozen_profile(frozen, profile, engine)

    def test_usage_lists_current_routing_profile(self):
        result = subprocess.run(['bash', str(SCRIPT)], cwd=ROOT, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn('legacy-v1|flex-v2|flex-v3', result.stderr)


if __name__ == '__main__':
    unittest.main()
