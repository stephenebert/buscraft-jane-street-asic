"""Source-pin mistakes should stop before any runtime work begins."""
import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from tools import qualify_trigger
from tools.recipe_source import PINNED, QUALIFIED_REVISION, check_recipe_source

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('portable_preflight', ROOT / 'demo/recipe-portable/run.py')
portable = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(portable)


@pytest.fixture
def qualified_source(tmp_path):
    source = tmp_path / 'source'
    for name in PINNED:
        destination = source / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        # The only changed pinned helper has its exact historical bytes retained.
        # Keep these tests usable in a shallow checkout or source archive.
        original = (ROOT / 'test/fixtures/protocol_program_c464e838.py.txt'
                    if name == 'tools/protocol_program.py' else ROOT / name)
        destination.write_bytes(original.read_bytes())
    return source


def test_matching_historical_sources_are_accepted(qualified_source):
    check_recipe_source(qualified_source)


@pytest.mark.parametrize('damage', ['changed', 'missing', 'symlink'])
def test_real_source_damage_names_the_separate_checkout(qualified_source, damage):
    path = qualified_source / 'tools/protocol_program.py'
    if damage == 'changed':
        path.write_bytes(path.read_bytes() + b'\n# changed helper\n')
    elif damage == 'missing':
        path.unlink()
    else:
        retained = path.with_suffix('.retained')
        path.rename(retained)
        path.symlink_to(retained.name)
    with pytest.raises(ValueError) as failure:
        check_recipe_source(qualified_source)
    message = str(failure.value)
    for text in ('tools/protocol_program.py', QUALIFIED_REVISION, 'separate full-history',
                 'absolute --recipe and --candidate', 'No Docker build or simulation'):
        assert text in message


def test_both_launchers_refuse_actual_mismatch_before_docker(tmp_path, capsys):
    recipe = tmp_path / 'recipe.json'
    recipe.write_text(json.dumps(dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)))
    # The new assembler in this checkout is intentionally not the old oracle's source.
    with pytest.raises(ValueError, match='tools/protocol_program.py'):
        check_recipe_source(ROOT)
    shared = ['--recipe', str(recipe), '--hardware-profile', 'flex-v3', '--engine', '0',
              '--pin-mapping', '0,1,2,3', '--writable-mask', '4']
    with patch.object(sys, 'argv', ['qualify_trigger.py', *shared, '--output', str(tmp_path / 'large')]), \
            patch.object(qualify_trigger.subprocess, 'run') as process:
        assert qualify_trigger.main() == 2
        process.assert_not_called()
    assert QUALIFIED_REVISION in capsys.readouterr().err
    assert not (tmp_path / 'large').exists()
    with patch.object(portable, 'checked', return_value=''), \
            patch.object(portable, 'local_docker') as docker, \
            patch.object(portable, 'prepare_runtime') as build, \
            patch.object(portable, 'run_qualification') as execute:
        assert portable.main([*shared, '--platform', 'linux/arm64', '--output', str(tmp_path / 'small')]) == 2
        docker.assert_not_called()
        build.assert_not_called()
        execute.assert_not_called()
    receipt = json.loads((tmp_path / 'small/receipt.json').read_text())
    assert receipt['status'] == 'invalid'
    assert QUALIFIED_REVISION in receipt['reason']
