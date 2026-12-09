# SPDX-License-Identifier: Apache-2.0
"""Trace the Build 7 HX711 pipeline and check each routed path in OpenSTA."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
TOP = "tt_um_stephen_ebert_flex6"
NET = f"final/nl/{TOP}.nl.v"
SPEF = f"final/spef/nom/{TOP}.nom.spef"
SDC = f"final/sdc/{TOP}.sdc"
PACKET = "078cdfc2d79274c8cb2bf43053d4be08d5007b3e6753d91bdad30ac95a5c6ef5"
IMAGE = ("ghcr.io/librelane/librelane@sha256:"
         "af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469")
CORNERS = ("fast_1p32V_m40C", "typ_1p20V_25C", "slow_1p08V_125C")
MODELS = ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v",
          "RM_IHPSG13_1P_core_behavioral_bm_bist.v", "RM_IHPSG13_1P_512x16_c2_bm_bist.v")


def require(test, label):
    if not test:
        raise ValueError(label)


def prepare(physical, work):
    with ZipFile(physical) as release:
        packet = release.read("build7-qualification.zip")
        require(sha256(packet).hexdigest() == PACKET, "wrong hosted packet")
        with ZipFile(BytesIO(packet)) as snapshot:
            for name in snapshot.namelist():
                if name in (NET, SPEF, SDC) or name.startswith(("lib/", "models/")):
                    snapshot.extract(name, work)
        original = (work / SDC).read_text()
        changed = original.replace("_delay 8.0000 ", "_delay 10.0000 ")
        require(changed.count("_delay 10.0000 ") == 42 and
                changed.count("-period 20.0000 ") == 1, "unexpected clock or IO budget")
        require(changed.encode() == release.read("checks/hx711-bound/stock.sdc"), "SDC")
        (work / "screen.sdc").write_text(changed)
        return json.loads(release.read("checks/hx711-bound/verified.json"))


def flops(netlist):
    """Follow escaped core signal names to the unique cell driving each Q."""
    cells = re.findall(r"sg13cmos5l_dfrbpq_1\s+(\w+)\s*\(([^;]*)\);", netlist)
    result = {}
    for name in ("input_meta[0]", "input_sync[0]", "pins[1]", "pins[2]"):
        net = "\\engines[0].core." + name
        driver, = [cell for cell, pins in cells if f".Q({net} )" in pins]
        result[name] = driver
    return result


def gate_test(work, capture, sync, launch, wrong):
    # OUT 0, DIR 2, LOAD 55, EDGE_SHIFT 0 rising -> 1, WAIT low, JMP 3.
    (work / "program.hex").write_text("1000 b002 4055 810c 8000 3003\n")
    (work / "probes.vh").write_text(
        f"wire meta = dut.{capture}.Q, synced = dut.{sync}.Q;\n"
        f'wire launch = $test$plusargs("wrong") ? dut.{wrong}.Q : dut.{launch}.Q;\n')
    fixture = HERE.parents[1] / "hx711_timing"
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "latency",
                    "-I", fixture, "-I", work, "-o", "test.vvp",
                    *["models/" + name for name in MODELS], NET, HERE / "latency.sv"],
                   cwd=work, check=True)
    for flags in ([], ["+wrong"]):
        run = subprocess.run(["vvp", "test.vvp", *flags], cwd=work, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        if flags:
            require(run.returncode != 0 and "pipeline mismatch" in run.stdout, run.stdout)
        else:
            require(run.returncode == 0 and "8 alternating transitions verified" in run.stdout,
                    run.stdout)


def timing(work, corner, capture, sync, launch, image):
    libs = [f"sg13cmos5l_stdcell_{corner}.lib",
            f"RM_IHPSG13_1P_512x16_c2_bm_bist_{corner.replace('m40C', 'm55C')}.lib"]
    script = [f"read_liberty /work/lib/{lib}" for lib in libs]
    script += [f"read_verilog /work/{NET}", f"link_design {TOP}", "read_sdc /work/screen.sdc",
               f"read_spef /work/{SPEF}", "report_worst_slack -max -digits 6",
               "report_worst_slack -min -digits 6"]
    paths = {"input": ("uio_in[0]", capture), "sync": (capture, sync),
             "commit": (sync, launch), "output": (launch, "uio_out[1]")}
    for label, (src, dst) in paths.items():
        start = f"[get_ports {{{src}}}]" if label == "input" else f"[get_pins {{{src}/CLK}}]"
        end = f"[get_ports {{{dst}}}]" if label == "output" else f"[get_pins {{{dst}/D}}]"
        for kind in ("max", "min"):
            script += [f'puts "BEGIN {label} {kind}"',
                       f"report_checks -from {start} -to {end} -path_delay {kind} "
                       "-format full_clock_expanded -digits 6"]
    (work / "audit.tcl").write_text("\n".join(script + ["exit", ""]))
    log = subprocess.check_output(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--cpus", "1",
         "-v", f"{work}:/work:ro", "--entrypoint", "sta", image, "-no_init", "-exit",
         "/work/audit.tcl"], text=True, stderr=subprocess.STDOUT)
    require(not re.search(r"^(?:Error|Fatal|Warning)[: ]", log, re.M), log[:500])
    data = {}
    for kind in ("max", "min"):
        require(float(re.search(r"worst slack " + kind + r"\s+([-\d.]+)", log)[1]) > 0,
                "full-chip timing failed")
    for label, (src, dst) in paths.items():
        data[label] = {}
        for kind in ("max", "min"):
            path = log.split(f"BEGIN {label} {kind}\n")[1].split("BEGIN ")[0]
            require(f"Startpoint: {src} (" in path and f"Endpoint: {dst} (" in path and
                    f"Path Type: {kind}" in path, path[:300])
            slack = float(re.search(r"([-\d.]+)\s+slack \(MET\)", path)[1])
            require(slack > 0, path[:300])
            data[label][kind] = slack
    # Worst phase + two registered transfers + the external path budgets
    # remaining after subtracting setup slack. Internal slacks are checks,
    # never credits against the response deadline.
    response = round(3 * 20 + (20 - data["input"]["max"]) + (20 - data["output"]["max"]), 6)
    require(response < 100, (corner, response))
    return {"slack_ns": data, "bound_ns": response, "extra_cycle_ns": round(response + 20, 6)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("physical", type=Path, help="Buscraft-physical.zip")
    parser.add_argument("--image", default=IMAGE, help="local container providing OpenSTA 2.7.0")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory).resolve()
        prior = prepare(args.physical, work)
        net = (work / NET).read_bytes()
        require(sha256(net).hexdigest() == prior["netlist_sha256"], "netlist")
        cells = flops(net.decode())
        capture = cells["input_meta[0]"]
        sync = cells["input_sync[0]"]
        launch, wrong = cells["pins[1]"], cells["pins[2]"]
        require((capture, launch) == (prior["capture_register"], prior["launch_register"]),
                "archived endpoints do not match the routed drivers")
        gate_test(work, capture, sync, launch, wrong)
        views = {}
        for corner in CORNERS:
            views[corner] = timing(work, corner, capture, sync, launch, args.image)
            for side in ("input", "output"):
                require(views[corner]["slack_ns"][side]["max"] ==
                        prior["corners"][corner]["input_output_slacks_ns"][side],
                        f"{corner} {side} slack differs from the archived measurement")
            require(views[corner]["bound_ns"] == prior["corners"][corner]["response_bound_ns"],
                    "independent bound disagrees with published result")
        result = {"sta_image": args.image, "netlist_sha256": sha256(net).hexdigest(), "packet_sha256": PACKET,
                  "engine_0_Q_drivers": cells, "alternating_transitions": 8,
                  "wrong_pin_rejected": True, "views": views}
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
