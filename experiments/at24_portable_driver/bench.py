"""Whole portable driver through existing public-pin EEPROM frontend."""
import json
import os
from pathlib import Path
import subprocess

import cocotb

from experiments.eeprom_breakpoint import firmware
from test_eeprom_breakpoint import Experiment, helper_request, helper_reply, plain
from test_programmable_output import Pins

CASES = (
    dict(id="instant_ready", selected="instant", control=None),
    dict(id="normal_busy", selected="busy", control=None),
    dict(id="permanently_busy", selected="busy", control="stuck_busy_fixed"),
)


async def observe(dut, condition, executable, path):
    spec = dict(condition, mode="paired", delay=0, driver="libdriver-complete")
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
                assert process.returncode == 0, "native program failed"
                break
            if op == "sleep":
                requested = request["request_ms"]
                assert type(requested) is int and 0 <= requested <= 10
                start = pins.cycles
                await pins.cycle(requested * 20000)
                experiment.session.advance(pins.cycles)
                assert not pins.status()["fault"], "watchdog expired during requested delay"
                response = "SLEEP %d" % ((pins.cycles - begin) // 20000)
                ipc.append(dict(cycle=pins.cycles, direction="scheduler", requested_ms=requested,
                                actual_clocks=pins.cycles - start))
            elif op in ("write", "write_read"):
                result, byte = await experiment.transfer(request)
                response = "IO %d %d %d" % (result, (pins.cycles - begin) // 20000, byte)
            else:
                raise AssertionError("unsupported native operation: " + str(request))
            ipc.append(dict(cycle=pins.cycles, direction="reply", payload=response))
            helper_reply(process, response)
        else:
            raise AssertionError("native request budget exhausted")
    except Exception as error:
        failure = repr(error)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        trace = experiment.trace(ipc, final)
        trace.update(failure=failure, helper_returncode=process.returncode,
                     helper_stderr=process.stderr.read())
        path.write_text(json.dumps(plain(trace), indent=2) + "\n")
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()
    status = pins.status()
    status.update(fault=bool(status["fault"]), error=bool(status["error"]))
    runtime = dict(begin_cycle=begin, elapsed_clocks=pins.cycles - begin,
                   end_status=status, released=not bool(pins.direction & 3),
                   controller_completed=bool(experiment.controller and experiment.controller.done))
    row = dict(spec=spec, runtime=runtime, transfers=plain(experiment.transfers),
               trace="traces/" + path.name,
               public_rx=[event for event in experiment.host.events if event["event"] == "public_rx"],
               first_reply_divergence=plain(experiment.session.first_reply_divergence),
               selected_model=experiment.session.selected, retired=list(experiment.session.retired))
    pins.peer = None
    await pins.command(3, 0)
    return row


@cocotb.test()
async def portable_at24_public_pin_regression(dut):
    output = Path(os.environ["PORTABLE_AT24_OUTPUT"])
    executable = output / "driver/at24-portable"
    (output / "traces").mkdir()
    rows = []
    for spec in CASES:
        rows.append(await observe(dut, spec, executable, output / "traces" / (spec["id"] + ".json")))
        print("PORTABLE_DRIVER_OBSERVED " + spec["id"], flush=True)
    (output / "observations.json").write_text(json.dumps(rows, indent=2) + "\n")
