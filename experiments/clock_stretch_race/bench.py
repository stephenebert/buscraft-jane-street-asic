"""Public-port recorder for the coupled production ASIC / authentic controller."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer, ValueChange
from cocotb.utils import get_sim_time

from experiments.clock_stretch_race.program import firmware
from test_programmable_output import Pins


def value(signal):
    assert signal.value.is_resolvable, "unknown public signal: " + signal._name
    return int(signal.value)


def snapshot(dut):
    return dict(time_ps=int(get_sim_time(unit="ps")),
                **{name: value(getattr(dut, name)) for name in (
                    "scl", "sda", "mscl_oe_n", "msda_oe_n", "cmd_ack", "al",
                    "uio_out", "uio_oe", "ui_in", "uio_in", "rst_n", "ena",
                    "mrst_n", "men", "cmd")})


async def record(dut, rows):
    while True:
        await ValueChange(dut.observed)
        await Timer(1, unit="ps")
        rows.append(snapshot(dut))


async def controller_clock(dut, phase_ps):
    dut.mclk.value = 0
    await Timer(25000 + phase_ps, unit="ps")
    while True:
        dut.mclk.value = 1
        await Timer(25000, unit="ps")
        dut.mclk.value = 0
        await Timer(25000, unit="ps")


async def run_case(dut, phase_ps, hold):
    dut.mclk.value = 0
    dut.mrst_n.value = 0
    dut.men.value = 0
    dut.cmd.value = 0
    dut.divider.value = 9
    clock = cocotb.start_soon(controller_clock(dut, phase_ps))
    pins = Pins(dut)
    await pins.reset()
    program = firmware(255 if hold == 0 else 1, 1 if hold == 0 else hold)
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    await pins.cycle(32)
    rows = [snapshot(dut)]
    watcher = cocotb.start_soon(record(dut, rows))
    start = int(get_sim_time(unit="ps"))
    dut.mrst_n.value = 1
    dut.men.value = 1
    dut.cmd.value = 4
    completed = False
    for unused in range(1000):
        await pins.cycle()
        if value(dut.cmd_ack):
            completed = True
            break
    end = int(get_sim_time(unit="ps"))
    # End the observed command interval before any cleanup command or reset.
    rows.append(snapshot(dut))
    watcher.cancel()
    result = dict(phase_ps=phase_ps, hold_clocks=hold, program=program.words,
                  command_start_ps=start, command_end_ps=end, completed=completed,
                  end_status=pins.status(), rows=rows)
    dut.cmd.value = 0
    dut.men.value = 0
    dut.mrst_n.value = 0
    await pins.command(3, 0)
    clock.cancel()
    return result


@cocotb.test()
async def frozen_clock_stretch_matrix(dut):
    output = Path(os.environ["STRETCH_OUTPUT"])
    rows = []
    for phase in (0, 12500, 25000, 37500):
        for hold in range(41):
            result = await run_case(dut, phase, hold)
            rows.append(result)
            (output / "observations.json").write_text(json.dumps(rows, indent=2) + "\n")
    assert len(rows) == 164
