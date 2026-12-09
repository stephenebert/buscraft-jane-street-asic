"""The public-pin monitor must not turn later HDL unknowns into passing zeros."""

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import cocotb
from cocotb.types import Logic, LogicArray
import pytest

from test_programmable_output import Pins


def test_known_pin_values_are_preserved(monkeypatch):
    monkeypatch.setattr(cocotb.utils, "get_sim_time", lambda **kwargs: 1)
    for value, expected in ((Logic("0"), 0), (Logic("1"), 1),
                            (LogicArray("10100101"), 0xA5)):
        assert Pins._value(SimpleNamespace(_name="test_pin", value=value)) == expected


def test_unknown_pin_values_are_allowed_only_at_time_zero(monkeypatch):
    for value in (Logic("X"), Logic("Z"), LogicArray("1000000X"), LogicArray("Z0000001")):
        signal = SimpleNamespace(_name="test_pin", value=value)
        monkeypatch.setattr(cocotb.utils, "get_sim_time", lambda **kwargs: 0)
        assert Pins._value(signal) == 0
        for tick in (1, 500000):
            monkeypatch.setattr(cocotb.utils, "get_sim_time", lambda **kwargs: tick)
            with pytest.raises(AssertionError, match="Unknown value on test_pin:"):
                Pins._value(signal)


def test_resolve_x_environment_cannot_hide_unknown_pin_values():
    # cocotb reads this setting on import, so use a fresh interpreter. Prove
    # that ordinary int conversion masks X/Z in this environment, then demand
    # that the monitor rejects those same values before conversion.
    root = Path(__file__).resolve().parents[1]
    script = """
import sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import cocotb
from cocotb.types import LogicArray
from test_programmable_output import Pins
cocotb.utils.get_sim_time = lambda **kwargs: 1
for unknown in ('X', 'Z'):
    assert int(LogicArray('0000000' + unknown)) == 0
    signal = SimpleNamespace(_name='output', value=LogicArray('0000000' + unknown))
    try:
        Pins._value(signal)
    except AssertionError as error:
        assert str(error).startswith('Unknown value on output:')
    else:
        raise AssertionError('resolver hid ' + unknown)
"""
    environment = {**os.environ, "COCOTB_RESOLVE_X": "ZEROS"}
    subprocess.run([sys.executable, "-c", script, str(root / "test")],
                   cwd=root, env=environment, check=True, capture_output=True, text=True)
