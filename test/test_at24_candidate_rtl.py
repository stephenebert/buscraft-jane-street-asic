"""Run an external candidate's isolated AT24 helpers through public RTL pins.

Behavioral verdicts are evaluated separately from raw pin transitions. The
historical experiment and its version-specific assertions are unchanged.
"""

import json
import os
from pathlib import Path
import subprocess

import cocotb

from experiments.eeprom_breakpoint import firmware
from test_eeprom_breakpoint import (
    CLOCKS_PER_MS, Experiment, helper_reply, helper_request, plain,
)
from test_programmable_output import Pins


CASES = (
    dict(id="instant_ready", selected="instant", sleep_ms=5, control=None),
    dict(id="normal_wakeup", selected="busy", sleep_ms=1, control=None),
    dict(id="delayed_wakeup", selected="busy", sleep_ms=5, control=None),
    dict(id="permanently_busy", selected="busy", sleep_ms=5, control="stuck_busy_fixed"),
)


async def observe_candidate(dut, spec, executable, trace_path):
    pins = Pins(dut)
    pins.input_override = None
    pins.set_external(3, 3)
    await pins.reset()
    program = firmware()
    await pins.load(program.words)
    await pins.start(program.words, model=False)
    begin = pins.cycles
    experiment = Experiment(pins, program, spec)
    pins.peer = experiment.peer
    await pins.advance_to_pause(1000)
    ipc, final, failure = [], None, None
    process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, bufsize=1)
    try:
        for unused in range(256):
            request = helper_request(process)
            ipc.append(dict(cycle=pins.cycles, direction="request", payload=request))
            op = request["op"]
            if op == "final":
                final = request
                process.wait(timeout=5)
                assert process.returncode == 0, "native helper exited unsuccessfully"
                break
            if op == "time":
                response = "TIME %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
            elif op == "sleep":
                assert request["request_ms"] == 1, "only 1 ms sleep requests are supported"
                start = pins.cycles
                await pins.cycle(spec["sleep_ms"] * CLOCKS_PER_MS)
                experiment.session.advance(pins.cycles)
                assert not pins.status()["fault"], "watchdog expired during scheduler sleep"
                response = "SLEEP %d" % ((pins.cycles - begin) // CLOCKS_PER_MS)
                ipc.append(dict(cycle=pins.cycles, direction="scheduler", requested_ms=1,
                                actual_clocks=pins.cycles - start))
            elif op in ("write", "write_read"):
                result, byte = await experiment.transfer(request)
                response = "IO %d %d %d" % (result, (pins.cycles - begin) // CLOCKS_PER_MS, byte)
            else:
                raise AssertionError("unsupported native operation: " + str(request))
            ipc.append(dict(cycle=pins.cycles, direction="reply", payload=response))
            helper_reply(process, response)
        else:
            raise AssertionError("native helper request budget exhausted")
    except Exception as error:
        # Preserve a bad candidate's trace and continue the remaining conditions.
        # This is an inconclusive/error run, never a passing regression check.
        failure = repr(error)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        trace = experiment.trace(ipc, final)
        trace.update(failure=failure, helper_returncode=process.returncode,
                     helper_stderr=process.stderr.read())
        trace_path.write_text(json.dumps(plain(trace), indent=2) + "\n")
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()
    status = pins.status()
    # Pins exposes register bits as integers; the saved contract uses booleans.
    status.update(fault=bool(status["fault"]), error=bool(status["error"]))
    runtime = dict(begin_cycle=begin, elapsed_clocks=pins.cycles - begin,
                   end_status=status, released=not bool(pins.direction & 3))
    pins.peer = None
    await pins.command(3, 0)
    return dict(spec=spec, runtime=runtime, trace="traces/" + trace_path.name,
                execution_error=failure)


@cocotb.test()
async def candidate_at24_public_pin_regression(dut):
    output = Path(os.environ["AT24_CANDIDATE_OUTPUT"])
    manifest = json.loads((output / "drivers/manifest.json").read_text())
    trace_dir = output / "traces"
    trace_dir.mkdir()
    rows = []
    for condition in CASES:
        spec = dict(condition, driver="candidate", mode="paired", delay=0, kind="candidate")
        rows.append(await observe_candidate(dut, spec, manifest["paths"]["candidate"],
                                            trace_dir / (spec["id"] + ".json")))
        print("CANDIDATE_OBSERVED " + spec["id"], flush=True)
    (output / "observations.json").write_text(json.dumps(rows, indent=2) + "\n")
