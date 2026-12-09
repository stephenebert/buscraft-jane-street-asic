# SPDX-License-Identifier: Apache-2.0
"""The default build and its output-path repair must match the qualified inputs."""
import shutil
import subprocess
from pathlib import Path

import pytest

from tools import check_buscraft_build as binding


@pytest.fixture
def checkout(tmp_path):
    for name in (*binding.PROJECT_FILES, binding.STOCK_RECEIPT, binding.EVIDENCE, binding.HOOK):
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if name in binding.PROJECT_FILES:
            # Preserve the exact stock inputs when testing from a newer chip revision.
            original = subprocess.check_output(
                ["git", "show", "5a4f91812a8709fe7eb7ea2cf94e21f6b89cf942:" + name], cwd=binding.ROOT)
            dest.write_bytes(original)
        else:
            shutil.copyfile(binding.ROOT / name, dest)
    return tmp_path


def test_default_matches_repaired_build4(checkout):
    result = binding.verify(checkout)
    assert result['tiles'] == '8x4' and result['clock_hz'] == 40_000_000
    assert result['hardware_identity']['build_profile'] == 4
    assert result['local_stock_exports_sha256']['netlist'] == 'c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680'
    assert result['archived_hook_build']['exports_sha256']['netlist'] == '440b56f90a1263222de0717d242922063084ef7611dd86c9cfddf9b3eb7936de'


@pytest.mark.parametrize('path', (*binding.PROJECT_FILES, binding.STOCK_RECEIPT, binding.EVIDENCE, binding.HOOK))
def test_drift_rejects_before_cad(checkout, path):
    target = checkout / path
    target.write_bytes(target.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='changed'):
        binding.verify(checkout)


def test_sram_default_checks_every_registered_input(tmp_path):
    manifest = "experiments/sram512/qualification-inputs.sha256"
    paths = [entry.split(maxsplit=1)[1] for entry in (binding.ROOT / manifest).read_text().splitlines()]
    for name in [manifest, *paths]:
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binding.ROOT / name, dest)
    result = binding.verify_current(tmp_path)
    assert result["hardware_profile"] == "flex-sram-512"
    assert set(result["source_sha256"]) == set(paths)
    assert result["top_module"] == "tt_um_stephen_ebert_flex512"
    source = tmp_path / "src/flex_core.v"
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Registered Build 5 input changed"):
        binding.verify_current(tmp_path)
