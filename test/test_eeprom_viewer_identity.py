"""The recorded EEPROM viewer must bind its hardware label to an exact pair."""

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("eeprom_recorded_viewer", ROOT / "demo/eeprom-breakpoint/build_page.py")
viewer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(viewer)
CORE = "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a"
OLD = "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8"
NEW = "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"


def record(top, core):
    return {"source_sha256": {"src/project.v": top, "src/programmable_output.v": core}}


def test_exact_historical_and_reset_capture_pairs_remain_distinct():
    old = viewer.rtl_identity(record(OLD, CORE))
    new = viewer.rtl_identity(record(NEW, CORE))
    assert old["id"] == "synchronous-reset-baseline"
    assert new["id"] == "reset-capture-v1"
    assert OLD[:12] in old["label"] and NEW[:12] in new["label"]


@pytest.mark.parametrize("top,core", [("0" * 64, CORE), (NEW, "0" * 64), (OLD, None), (None, CORE)])
def test_unknown_or_incomplete_pair_is_not_labeled_as_qualified(top, core):
    with pytest.raises(ValueError, match="not an approved viewer identity"):
        viewer.rtl_identity(record(top, core))


def test_missing_source_record_cannot_select_a_hardware_label():
    with pytest.raises(ValueError, match="not an approved viewer identity"):
        viewer.rtl_identity({})
