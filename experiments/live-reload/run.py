# SPDX-License-Identifier: Apache-2.0
"""Run one reload or sweep its start time. No network access required."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from examples.build7.bridge.firmware import spi_target, uart_forwarder, DATA
from tools import protocol_program as op
from tools.sram_simulation import sram_models
from tools.hardware_profile import profile
from check import PHASES, inspect, req, label

KIT = "e1a42fe8c4ed2d062817f7da7b08c6d33c0fa2fefa40129512a7f6a4d928221f"
NET = "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a"
IMAGES = {
    "rtc": "0755109191f821d3fc197063c8f17cca96deee886987c3d1e4386cb97cfd382a",
    "modbus": "170637c66440a5ddbbac1b9a07ca86945129bd0805d77c709c798c923a6e9395",
    "pulse": "b017ad33c9689202a60083202934f10a2695e61a30d157b6b3ae6a40c75ab932",
    "spi": "c2c23fed2c0932fd4cf58de89281427c8af423eb4432ccdf8c0c823dfaa8183d",
    "uart": "8c1eabefd55a42f042b1c905a0ad3a1ba62539275b0ae297c6dc3aecd16b251c",
}


def setup(work):
    # Include all input aliases, even those the program never tests.
    routes = re.findall(r"configure\((\d),16'h([a-f0-9]+)\)", (HERE / "pilot.sv").read_text())
    req(
        routes == [("0", "1098"), ("1", "4c44"), ("2", "65b2"), ("3", "777f")],
        "check the four route descriptors",
    )

    with ZipFile(ROOT / "evidence/stateful-evidence.zip") as z:
        for group, role in [("i2c", "rtc"), ("serial", "modbus")]:
            image = z.read(f"stateful-evidence/kit/authors/{group}/{role}.hex")
            (work / (role + ".hex")).write_bytes(image)
    pulse = [op.direction(4), op.out(4), op.wait(45), op.out(0), op.wait(51), op.jump(1)]
    for name, image in [("pulse", pulse), ("spi", spi_target()), ("uart", uart_forwarder(DATA))]:
        (work / (name + ".hex")).write_bytes("".join("%04x\n" % v for v in image).encode())
    for name, digest in IMAGES.items():
        data = (work / (name + ".hex")).read_bytes()
        req(sha256(data).hexdigest() == digest, name + " firmware changed")
        # flex_core.v decodes data operations from bits 15:10. Every
        # address is literal, so even unreachable operations are covered.
        words = [int(x, 16) for x in data.split()]
        addresses = {w & 511 for w in words if w >> 10 == 0b010011}
        allowed = set(range(12)) if name in ("rtc", "modbus") else {257, 511}
        req(addresses <= allowed, f"{name} shared a word across the partition")
        print(f"{name}: {len(words)} words, SRAM addresses {sorted(addresses)}")


def gates(work, physical):
    req(sha256(physical.read_bytes()).hexdigest() == KIT, "physical ZIP hash")
    top = "tt_um_stephen_ebert_flex6.nl.v"
    files = [
        "models/RM_IHPSG13_1P_core_behavioral_bm_bist.v",
        "models/RM_IHPSG13_1P_512x16_c2_bm_bist.v",
        "models/sg13cmos5l_udp.v",
        "models/sg13cmos5l_stdcell.v",
        "final/nl/" + top,
    ]
    sources = []
    with ZipFile(physical) as z, ZipFile(BytesIO(z.read("build7-qualification.zip"))) as q:
        for member in files:
            dst = work / Path(member).name
            dst.write_bytes(q.read(member))
            sources.append(dst)
    req(sha256(sources[-1].read_bytes()).hexdigest() == NET, "gate netlist hash")
    return sources


def simulate(work, model, phase, shared=False):
    folder = work / model / ("shared" if shared else "separate") / label(phase)
    folder.mkdir(parents=True)
    for name in IMAGES:
        image = work / (name + ".hex")
        (folder / image.name).write_bytes(image.read_bytes())
    if shared:
        # A controlled violation. The consumer still waits on READY but
        # reads word 8 when notified, in both the control and reload runs.
        changed = uart_forwarder(8)
        original = uart_forwarder(DATA)
        req(
            len(original) == len(changed)
            and [(i, a, b) for i, (a, b) in enumerate(zip(original, changed)) if a != b]
            == [(6, 0x4D01, 0x4C08)],
            "expected one changed load",
        )
        (folder / "uart.hex").write_bytes("".join("%04x\n" % v for v in changed).encode())
    args = [
        "vvp",
        work / (model + ".vvp"),
        f"+S={int(phase>=0)}",
        "+X=52d3",
        "+Y=ba17",
        f"+PHASE={max(0,phase)}",
    ]
    result = subprocess.run(args, cwd=folder, text=True, stdout=subprocess.PIPE)
    req(result.returncode == 0 and "Done 140 frames" in result.stdout, result.stdout)
    return (folder / "pins.hex").read_text(), result.stdout


def save(z, model, phase, pins, log):
    raw = bytes.fromhex(pins)
    req(len(raw) == 448200, "incomplete run")
    records = re.findall(r"reload (\w+)\.hex at cycle (\d+)", log)
    durations = [int(x) for x in re.findall(r"(\d+) ns elapsed", log)]
    req(durations == ([207540] if phase < 0 else [207540, 505040, 207540]), "install time")
    req([r[0] for r in records] == ([] if phase < 0 else ["modbus", "rtc"]), "reload order")
    stem = f"{model}/{label(phase)}"
    # Omit the simulator's absolute path and version-dependent $finish text.
    for ext, data in [("bin", raw), ("txt", log.split("Done 140 frames")[0].encode())]:
        z.writestr(ZipInfo(stem + "." + ext), data, compress_type=ZIP_DEFLATED, compresslevel=9)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--physical", type=Path, help="Also simulate the routed gates using Buscraft-physical.zip"
    )
    p.add_argument(
        "--sweep", action="store_true", help="64 start offsets instead of just the first"
    )
    p.add_argument("--jobs", type=int, default=1, help="Concurrent vvp processes")
    p.add_argument("--out", type=Path, required=True, help="A new directory for the archive")
    args = p.parse_args()
    args.out.mkdir(parents=True)
    phases = PHASES if args.sweep else [0]
    target = args.out / "captures.zip"
    with tempfile.TemporaryDirectory() as tmp, ZipFile(target, "x") as z:
        work = Path(tmp)
        setup(work)
        inputs = {
            "rtl": sram_models(ROOT)
            + [ROOT / f for f in profile("flex-quad-wide-v1")["rtl_sources"]]
        }
        if args.physical:
            inputs["gates"] = gates(work, args.physical)
        for model, sources in inputs.items():
            subprocess.run(
                [
                    "iverilog",
                    "-g2012",
                    "-DFUNCTIONAL",
                    "-s",
                    "pilot",
                    "-I",
                    ROOT / "experiments/hx711_timing",
                    "-o",
                    work / (model + ".vvp"),
                    *sources,
                    HERE / "pilot.sv",
                ],
                check=True,
            )
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                jobs = [(i, pool.submit(simulate, work, model, i)) for i in [-1, *phases]]
                for i, job in jobs:
                    save(z, model, i, *job.result())
                    print(model, label(i), flush=True)
                tests = [(i, pool.submit(simulate, work, model, i, True)) for i in [-1, 0]]
                for i, job in tests:
                    save(z, model + "/shared", i, *job.result())
    inspect(target, phases, list(inputs))


if __name__ == "__main__":
    main()
