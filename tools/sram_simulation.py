"""Bind archived public-pin benches to the selected SRAM RTL for simulation."""
from pathlib import Path

from tools.hardware_profile import QUAD, SRAM, WIDE, profile


def bind_fixture(root, original, output, hardware=SRAM):
    """Return the bench and complete simulation source list for the selected design."""
    target = profile(hardware)
    sources = [root / path for path in target["rtl_sources"]]
    if hardware not in (SRAM, QUAD, WIDE):
        return original, sources
    original_top = "tt_um_stephen_ebert_flex dut"
    source = original.read_text()
    if source.count(original_top) != 1:
        raise ValueError(f"Unexpected DUT declaration in {original}")
    bound = output / original.name
    bound.write_text(source.replace(original_top, target["top"] + " dut"))
    return bound, sram_models(root) + sources


def sram_models(root):
    base = Path(root) / "test/models/ihp"
    return [
        base / "RM_IHPSG13_1P_core_behavioral_bm_bist.v",
        base / "RM_IHPSG13_1P_512x16_c2_bm_bist.v",
    ]
