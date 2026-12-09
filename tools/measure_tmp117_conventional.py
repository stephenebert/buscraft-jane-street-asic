#!/usr/bin/env python3
"""Map the verified ordinary sensor comparator, including runtime setup state.

Cell area is not routed area or timing closure. The standalone parallel setup
interface excludes a serial host transport and physical pads. This measurement
does not compare programmability with the general-purpose core.
"""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.measure_byte_population import liberty_cells


TOP = "tmp117_conventional_target"
SOURCE = "experiments/rtl/tmp117_conventional_target.v"
LIBRARY = ROOT / "build/tools/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
LIB_SHA = "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(command):
    result = subprocess.run([str(arg) for arg in command], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise RuntimeError(result.stdout[-8000:])
    return result.stdout.strip()


def main():
    gate_path = ROOT / "results/tmp117_conventional_rtl.json"
    gate = json.loads(gate_path.read_text())
    if gate.get("status") != "passed":
        raise RuntimeError("The independent conventional RTL gate must pass before mapping")
    gate_hashes = gate.get("source_sha256", gate.get("sources_sha256", {}))
    if gate_hashes.get(SOURCE) != digest(ROOT / SOURCE):
        raise RuntimeError("The passing gate does not match this RTL source")
    if digest(LIBRARY) != LIB_SHA:
        raise RuntimeError("The CMOS5L library differs from the pinned comparison library")
    paths = (SOURCE, "tools/measure_tmp117_conventional.py", "experiments/measure_byte_population.py",
             "docs/archive/peripherals/tmp117-conventional-rtl-contract.md", "results/tmp117_conventional_rtl.json")
    source_hashes = {name: digest(ROOT / name) for name in paths}
    build = ROOT / "build/tmp117-conventional-area"
    build.mkdir(parents=True, exist_ok=True)
    yosys = ROOT / "build/tools/oss-cad-suite/bin/yosys"
    script, log, netlist = (build / name for name in ("map.ys", "yosys.log", "mapped.json"))
    # JSON quoting is for Yosys script arguments, not shell command escaping.
    quote = lambda path: json.dumps(str(path))
    script.write_text("\n".join((
        "read_verilog -sv " + quote(ROOT / SOURCE),
        "synth -top " + TOP + " -flatten",
        "delete t:$scopeinfo",
        "check -assert",
        "select -assert-none t:$dlatch t:$adlatch t:$_DLATCH_*",
        "dfflibmap -liberty " + quote(LIBRARY),
        "abc -liberty " + quote(LIBRARY),
        "clean",
        "read_liberty -lib " + quote(LIBRARY),
        "check -assert",
        "stat -liberty " + quote(LIBRARY),
        "write_json " + quote(netlist),
        "write_verilog -noattr -noexpr " + quote(build / "mapped.v"),
        "",
    )))
    run([yosys, "-Q", "-T", "-q", "-l", log, "-s", script])
    library = liberty_cells(LIBRARY)
    module = json.loads(netlist.read_text())["modules"][TOP]
    counts = Counter(cell["type"] for cell in module["cells"].values())
    if any(kind not in library or library[kind]["latch"] for kind in counts):
        raise RuntimeError("Unmapped cell or latch in conventional target")
    area = sum(count * library[kind]["area"] for kind, count in counts.items())
    logged = re.findall(r"Chip area for module .*?:\s+([0-9.]+)", log.read_text())
    if not logged or abs(area - float(logged[-1])) > 0.02:
        raise RuntimeError("Liberty sum and mapper area disagree")
    flop_outputs = {bit for cell in module["cells"].values() if library[cell["type"]]["ff"]
                    for name, bits in cell["connections"].items()
                    if cell["port_directions"][name] == "output" for bit in bits}
    retained = {}
    for name, size in (("initial_value", 16), ("next_value", 16), ("reload", 19),
                       ("temperature", 16), ("remaining", 19), ("read_shift", 16)):
        bits = module["netnames"][name]["bits"]
        if len(bits) != size or len(set(bits)) != size or not set(bits).issubset(flop_outputs):
            raise RuntimeError("Unexpectedly removed runtime state: " + name)
        retained[name] = len(bits)
    if source_hashes != {name: digest(ROOT / name) for name in paths}:
        raise RuntimeError("Source changed during mapping")
    report = dict(status="passed", schema_version=1,
                  scope="Mapped standard-cell area of ordinary TMP117-subset FSM, registers and countdown",
                  sources_sha256=source_hashes, yosys=run([yosys, "-V"]),
                  library=LIBRARY.name, liberty_sha256=LIB_SHA,
                  pdk_revision="2bbec755dc67ca3db0261c3d6163e15735d66710",
                  mapped_cells=sum(counts.values()), cell_area_um2=round(area, 6),
                  flip_flop_cells=sum(count for kind, count in counts.items() if library[kind]["ff"]),
                  cell_types=dict(sorted(counts.items())), retained_named_state_bits=retained,
                  no_latches=True, timing_analyzed=False, physical_fit_analyzed=False,
                  included=["I2C address, pointer, write and read state machine and two input synchronizer stages",
                            "Initial/next temperature and duration setup registers plus disabled-only parallel decoder",
                            "Current result, countdown, ready/ALERT and 16-bit atomic response snapshot"],
                  excluded=["Serial host transport, physical pads, clock tree, placement and routing",
                            "Writable instruction memory and support for other devices or protocols",
                            "Analog sensor behavior and unselected TMP117 features"],
                  artifacts={str(path.relative_to(ROOT)): digest(path)
                             for path in (script, log, netlist, build / "mapped.v")})
    output = ROOT / "results/tmp117_conventional_area.json"
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "mapped_cells", "cell_area_um2", "flip_flop_cells")}))


if __name__ == "__main__":
    main()
