# SPDX-License-Identifier: Apache-2.0
"""Run a production-assembled HX711 image through both RTL loader revisions."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "demo/asic-bringup")]
from diagnostic_host import Link  # noqa: E402
from flex_host import HostError  # noqa: E402
from experiments.flexibility.check_host import Simulation  # noqa: E402
from experiments.hx711_timing.firmware import channel_program  # noqa: E402
from tools.diagnostic_upload import upload_verified_program  # noqa: E402
from tools.protocol_program import EDGE_INSTRUCTION_SET, direction, jump, out  # noqa: E402
from tools.reproduction_inputs import executable  # noqa: E402


def require(condition, message):
    if not condition:
        raise ValueError(message)


def output_bit(sim):
    sample = sim.sample
    require(
        sample["oe"] == 2 and sample["uo"] >> 5 == 1,
        "sensor output or engine state changed",
    )
    return (sample["pins"] >> 1) & 1


def read_conversion(sim, pulses):
    # The full firmware waits one conversion interval. Leave SCK low throughout.
    for _ in range(55):
        if output_bit(sim) == 0:
            break
        sim.advance(10_000)
    else:
        raise ValueError("sensor did not signal ready")
    sim.advance(8)
    word = 0
    for bit in range(pulses):
        sim.inputs(1)
        sim.advance(8)
        sim.inputs(0)
        sim.advance(8)
        value = output_bit(sim)
        if bit < 24:
            word = (word << 1) | value
        else:
            require(value == 1, "DOUT must signal busy on the gain-selection pulses")
    return word


def exercise(sim, prepared):
    sim.reset()
    sim.inputs(0)
    # Capture the same UI values driven into the RTL. Decode the payload of
    # each *committed* request independently of the high-level method called.
    requests = []

    def write_ui(value):
        if (sim.sample["ui"] ^ value) & 1:
            requests.append(value)
        sim.write_ui(value)

    engine = Link(write_ui, sim.read_uo, sim.advance).engine(0)
    image = channel_program(prepared=True)
    identity = engine.identify()
    target = EDGE_INSTRUCTION_SET
    if not prepared:
        # A mistakenly accepted upload would first stop this same running engine.
        sentinel = (direction(4), out(4), jump(2, "flex-v3"))
        engine.replace(sentinel)
        engine.start()
        sim.advance(12)
        require(
            sim.sample["oe"] == 4 and sim.sample["pins"] & 4, "sentinel did not start"
        )
        requests.clear()
        try:
            upload_verified_program(engine, image, hardware_instruction_set=target)
        except (HostError, ValueError) as error:
            reason = str(error)
        else:
            raise ValueError("previous hardware accepted the edge instruction")
        low = high = 0
        commands = []
        for value in requests:
            kind = (value >> 1) & 3
            nibble = value >> 4
            if kind == 0:
                low = nibble
            elif kind == 1:
                high = nibble
            elif kind == 2:
                commands.append((nibble, high << 4 | low))
        require(identity["build_profile"] == 3, "wrong negative-control hardware")
        require(
            commands == [(3, selector) for selector in range(0x20, 0x26)],
            "old-hardware refusal must issue only the six identity commands",
        )
        require(
            engine.status()["running"]
            and sim.sample["oe"] == 4
            and sim.sample["pins"] & 4,
            "refusal disturbed the existing program",
        )
        return {
            "identity": identity,
            "refusal": reason,
            "commands": commands,
            "previous_program_running": True,
        }

    receipt = upload_verified_program(engine, image, hardware_instruction_set=target)
    require(
        identity == receipt["hardware_identity"]
        and identity["build_profile"] == 4
        and identity["features"] & 0x20,
        "wrong hardware identity",
    )
    require(
        receipt["transport_receipt"]["slots_verified"] == 128
        and not engine.status()["running"],
        "upload did not finish verified and stopped",
    )
    engine.start()
    sim.advance(16)
    require(output_bit(sim) == 1, "missing initial busy indication")
    # Pulse count selects the *next* conversion. No upload or host command
    # occurs between these frames.
    requests.clear()
    pulses = (26, 27, 25, 25)
    observed = [read_conversion(sim, count) for count in pulses]
    require(
        observed == [0x123456, 0xE1C387, 0x5321C7, 0x123456],
        "wrong A/128, B/32, A/64, A/128 sequence: " + repr(observed),
    )
    require(not requests, "unexpected host intervention between conversions")
    return {
        "identity": identity,
        "image_sha256": receipt["image_sha256"],
        "words": len(image.words),
        "verified_slots": 128,
        "pulses": pulses,
        "wire_words": [f"{value:06x}" for value in observed],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    compiler, simulator = executable(args.iverilog), executable(args.vvp)
    result_dir = args.output.resolve()
    result_dir.mkdir(parents=True, exist_ok=False)
    project = result_dir / "hardware"
    subprocess.run(
        [sys.executable, "-B", ROOT / "tools/prepare_edge_hardware.py", project],
        check=True,
    )
    # Reuse the public-pin transport, with the clock set to the two designs' 25 ns period.
    bench = (ROOT / "experiments/flexibility/host_tb.v").read_text()
    clock = "always #25 clk=~clk;"
    require(
        bench.count(clock) == 1, "unexpected clock declaration in the shared fixture"
    )
    fixture = result_dir / "host_tb.v"
    fixture.write_text(bench.replace(clock, "always #12.5 clk=~clk;"))
    report = {}
    for name, source in (("previous", ROOT / "hardware/build3/src"), ("prepared", project / "src")):
        folder = result_dir / name
        folder.mkdir()
        binary = folder / "sim.vvp"
        files = [source / n for n in ("flex_core.v", "flex_loader.v", "flex_top.v")]
        subprocess.run(
            [compiler, "-g2012", "-s", "flex_host_tb", "-o", binary, *files, fixture],
            check=True,
        )
        with closing(Simulation(simulator, binary, folder)) as sim:
            report[name] = exercise(sim, name == "prepared")
        report[name]["rtl_sha256"] = {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files
        }
    (result_dir / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        "Previous revision kept running. Prepared revision returned",
        *report["prepared"]["wire_words"],
    )


if __name__ == "__main__":
    main()
