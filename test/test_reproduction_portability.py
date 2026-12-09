# SPDX-License-Identifier: Apache-2.0
"""Current replay prerequisites must be explicit and exported inputs stay bound."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

import pytest

from tools import reproduction_inputs as inputs

ROOT = Path(__file__).resolve().parents[1]


def test_exported_source_does_not_inherit_parent_git_identity(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    export = tmp_path / 'export'
    export.mkdir()
    with patch.object(inputs.subprocess, 'check_output', side_effect=AssertionError('git must not run')):
        assert inputs.source_commit(export) is None
        with pytest.raises(ValueError, match='full git clone'):
            inputs.require_checkout(export, 'Physical reproduction')


def test_checkout_identity_ignores_inherited_git_environment(tmp_path, monkeypatch):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'source.txt').write_text('source fixture\n')
    subprocess.run(['git', 'add', 'source.txt'], cwd=tmp_path, check=True)
    subprocess.run(['git', '-c', 'user.name=Portability fixture',
                    '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture'],
                   cwd=tmp_path, check=True)
    expected = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=tmp_path, text=True).strip()
    monkeypatch.setenv('GIT_DIR', str(ROOT / '.git'))
    monkeypatch.setenv('GIT_WORK_TREE', str(ROOT))
    assert inputs.source_commit(tmp_path) == expected


def test_executable_uses_path_and_preserves_selected_wrapper(tmp_path, monkeypatch):
    tool = tmp_path / 'real-tool'
    tool.write_text('#!/bin/sh\nexit 0\n')
    tool.chmod(0o755)
    wrapper = tmp_path / 'yosys'
    wrapper.symlink_to(tool)
    monkeypatch.setenv('PATH', str(tmp_path))
    assert inputs.executable('yosys') == wrapper
    assert inputs.executable(wrapper) == wrapper
    with pytest.raises(ValueError, match='install it on PATH'):
        inputs.executable('missing-tool')


@pytest.mark.parametrize('revision,files', [(inputs.BASELINE, inputs.BASELINE_RTL), (inputs.FROZEN, inputs.FROZEN_RTL)])
def test_baseline_rtl_works_without_git_and_rejects_changed_retained_source(tmp_path, revision, files):
    for name, (relative, expected) in files.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
        with patch.object(inputs.subprocess, 'check_output', side_effect=AssertionError('git must not run')):
            assert hashlib.sha256(inputs.revision_rtl(tmp_path, revision, name)).hexdigest() == expected
        target.write_bytes(target.read_bytes() + b'\n// changed retained source\n')
        with pytest.raises(ValueError, match='Retained baseline RTL changed'):
            inputs.revision_rtl(tmp_path, revision, name)


def test_arbitrary_revision_in_source_zip_explains_full_history_prerequisite(tmp_path):
    with pytest.raises(ValueError, match='full git clone'):
        inputs.revision_rtl(tmp_path, 'unavailable-history', 'flex_core.v')


def test_identity_regression_frozen_acceptance_hashes_match_shipped_files():
    from experiments.identity_regression import run
    assert set(run.TEST_SHA256) == set(run.TESTS)
    assert all(run.sha(ROOT / name) == expected for name, expected in run.TEST_SHA256.items())


def test_exported_formal_source_prepares_hash_bound_adaptation_without_git(tmp_path):
    from experiments.identity_formal import run
    original = ROOT / 'experiments/identity_formal'
    spec = json.loads((original / 'plan.json').read_text())
    names = set(spec['source_sha256']) | {'tools/reproduction_inputs.py'}
    names |= {'experiments/identity_formal/' + name for name in ('run.py', 'PLAN.md', 'plan.json', 'plan.sha256')}
    source = tmp_path / 'export'
    for name in names:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        original = ROOT / ('hardware/build3' if name in run.RTL else '') / name
        shutil.copyfile(original, target)
    output = tmp_path / 'formal-output'
    # Stop at the external proof boundary; this test does not invoke a CAD tool.
    with patch.object(run, 'ROOT', source), patch.object(run, 'HERE', source / 'experiments/identity_formal'), \
         patch.object(sys, 'argv', ['run.py', '--output', str(output), '--yosys', sys.executable]), \
         patch.object(run.subprocess, 'check_output', side_effect=AssertionError('git must not run')), \
         patch.object(run.subprocess, 'run', side_effect=RuntimeError('proof boundary')):
        with pytest.raises(RuntimeError, match='proof boundary'):
            run.main()
    report = json.loads((output / 'result.json').read_text())
    assert report['source_base_commit'] is None
    assert report['status'] == 'failed'
    assert {name: report['source_sha256'][name] for name in spec['source_sha256']} == spec['source_sha256']
    assert (output / 'adaptations.json').is_file()
    assert 'exported source; see source_sha256' in (output / 'adapted-source/experiments/formal_ownership/plan.json').read_text()


@pytest.mark.parametrize('mode,optimize', [('-O', None), ('-OO', None), (None, '1'), (None, '2')])
@pytest.mark.parametrize('entrypoint', [
    "from experiments.reply_sequence.check_timing import verify; verify(path, path)",
    "from experiments.identity_host.run import execute; execute(None, None, path)",
    "from experiments.linux_host_bridge.verify import run; run(path)",
    "import experiments.identity_adapters.client",
])
def test_assertion_evidence_refuses_optimization_before_io(tmp_path, mode, optimize, entrypoint):
    output = tmp_path / 'must-not-exist'
    env = os.environ.copy()
    env.pop('PYTHONOPTIMIZE', None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    if optimize is not None:
        env['PYTHONOPTIMIZE'] = optimize
    command = [sys.executable, '-B', *([mode] if mode else []), '-c',
               'from pathlib import Path; path=Path(%r); %s' % (str(output), entrypoint)]
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode != 0
    assert 'requires assertions' in result.stderr
    assert not output.exists()


@pytest.mark.parametrize('folder,pattern,expected', [
    ('experiments/identity_host', 'test_host.py', 13),
    ('test', 'test_program_upload.py', 8),
])
def test_embedded_host_discovery_survives_preloaded_stdlib_package(folder, pattern, expected):
    # Importing CPython's test first reproduces the package-name collision while
    # discovery by filesystem path must still load the local suite.
    command = '''import sys, types, unittest
stdlib = types.ModuleType('test'); stdlib.__path__ = []
sys.modules['test'] = stdlib
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern=sys.argv[2])
result = unittest.TextTestRunner().run(suite)
raise SystemExit(0 if result.wasSuccessful() and result.testsRun == int(sys.argv[3]) else 1)
'''
    result = subprocess.run([sys.executable, '-B', '-c', command, folder, pattern, str(expected)],
                            cwd=ROOT, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
