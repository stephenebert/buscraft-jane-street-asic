"""Bound the registered response using the actual routed input and output paths."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TOP = "tt_um_stephen_ebert_flex"
LIBRARIES = {
    "fast_1p32V_m40C": "af12d75a72d19648fa690027d29843fbae550aa91f4e40dd3339c7116d6e425d",
    "typ_1p20V_25C": "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad",
    "slow_1p08V_125C": "3ee222c580ba33acb2131ac2bf224ff8ee9700751835b73aaec72b670bb31d3c",
}
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.prepared_bit.candidate import SOURCE, materialize  # noqa: E402
from experiments.qualification_8x4.stock_constraints import SIGNOFF_SHA, signoff_from_route


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unique(paths):
    paths = list(paths)
    if len(paths) != 1:
        raise ValueError(f"expected one path, found {paths}")
    return paths[0]


def verify_rtl_sources(bound_sources, prepared, identified):
    """Match every design source to the requested firmware and loader revision."""
    if identified and not prepared:
        raise ValueError("build 4 requires the prepared-edge core")
    with tempfile.TemporaryDirectory() as tmp:
        core = materialize(Path(tmp) / "flex_core.v") if prepared else SOURCE
        expected = {"flex_core.v": sha(core), "flex_top.v": sha(SOURCE.parent / "flex_top.v"),
                    "flex_loader.v": sha(SOURCE.parent / "flex_loader.v")}
    if identified:
        tested = json.loads((HERE / "identified-upload.json").read_text())["prepared"]
        if tested["identity"] != {"magic": 0xBCF1, "loader_abi": 0x100, "isa": 3,
                                  "features": 0x3F, "program_words": 128, "build_profile": 4}:
            raise ValueError("missing tested build-4 hardware identity")
        expected["flex_loader.v"] = "cfaf5d3c233aa6ce1c08df80a16f878a179bcf9beb7f03c22c054bb272262b2b"
        if expected != tested["rtl_sha256"]:
            raise ValueError("build-4 RTL differs from the verified upload")
    if any(bound_sources["src/" + name] != digest for name, digest in expected.items()):
        raise ValueError("routed RTL differs from the requested core, top or loader")
    return expected


def registered_driver(netlist, signal):
    # Match the Q pin that drives the named Yosys net. Other fanout cells also
    # mention the same net on inputs and must not be used as timing endpoints.
    drivers = []
    for cell in re.finditer(
        r"^\s*sg13cmos5l_\w+\s+(\S+)\s*\(([^;]+)\);", netlist, re.M
    ):
        if re.search(r"\.Q\(\s*\\" + re.escape(signal) + r"\s*\)", cell[2]):
            drivers.append(cell[1])
    return unique(drivers)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--final", required=True, type=Path, help="the final LibreLane export tree"
    )
    p.add_argument(
        "--lib-dir", required=True, type=Path, help="stdcell Liberty directory"
    )
    p.add_argument("--image", required=True, help="local LibreLane Docker image digest")
    p.add_argument(
        "--audit",
        type=Path,
        required=True,
        help="source-bound successful 8x4 physical audit",
    )
    p.add_argument("--prepared", action="store_true")
    p.add_argument("--identified", action="store_true", help="use the prepared-edge RTL with hardware ID 4")
    a = p.parse_args()
    prepared = a.prepared or a.identified
    final, libs, out = [v.resolve() for v in (a.final, a.lib_dir, a.output)]
    out.mkdir(parents=True, exist_ok=False)
    net = unique((final / "nl").glob("*.nl.v"))
    spef = unique((final / "spef/nom").glob("*.spef"))
    sdc = unique((final / "sdc").glob("*.sdc"))
    audit = json.loads(a.audit.read_text())
    if (
        audit.get("schema") != "buscraft-matched-8x4-audit-v1"
        or audit.get("status") != "passed"
        or audit["checked_physical_metrics"] != 28
        or audit["rc_corner"] != "nom"
    ):
        raise ValueError("missing or incomplete 8x4 physical audit")
    if (
        a.image != audit["source"]["runtime"]
        or "@sha256:" not in a.image
        or audit["source"]["pdk"] != "89d42ee6d2fd9b50b86a1aada6fee6673c3e6008"
    ):
        raise ValueError("provide the layout's immutable runtime and pinned PDK")
    rtl_sha256 = verify_rtl_sources(audit["source"]["inputs_sha256"], prepared, a.identified)
    for key, path in (("netlist", net), ("spef", spef), ("sdc", sdc)):
        if audit["exports_sha256"][key] != sha(path):
            raise ValueError(f"{key} differs from the checked layout")
    text = net.read_text()
    capture = registered_driver(text, "engines[0].core.input_meta[0]")
    launch = registered_driver(text, "engines[0].core.pins[1]")
    constraints = sdc.read_text()
    signoff = sdc
    if "stock_signoff_sdc_sha256" in audit:
        if audit["stock_signoff_sdc_sha256"] != SIGNOFF_SHA:
            raise ValueError("Unrecognized stock signoff constraint hash")
        constraints = signoff_from_route(constraints)
        signoff = out / "signoff.sdc"
        signoff.write_text(constraints)
    elif "-max -add_delay [get_ports {uio_out[1]}]" in constraints:
        raise ValueError("Stock route export requires audited stock signoff evidence")
    checks = [
        r"create_clock[^\n]*-period 25(?:\.0+)?\s",
        r"set_input_delay 10\.0+ [^\n]*\{uio_in\[0\]\}",
        r"set_output_delay 10\.0+ [^\n]*\{uio_out\[1\]\}",
        r"set_propagated_clock",
        r"set_clock_uncertainty 0\.2500",
        r"set_timing_derate -early 0\.9500",
        r"set_timing_derate -late 1\.0500",
    ]
    if not all(re.search(pattern, constraints) for pattern in checks):
        raise ValueError("timing constraints differ from 25 ns and 10 ns I/O profile")
    report = dict(
        netlist=sha(net),
        spef=sha(spef),
        sdc=sha(sdc),
        signoff_sdc=sha(signoff),
        capture=capture,
        launch=launch,
        physical_audit=sha(a.audit),
        tool_image=a.image,
        clock_ns=25,
        input_external_ns=10,
        output_external_ns=10,
        rtl_sha256=rtl_sha256,
        response_core_cycles=3 if prepared else 4,
        corners={},
    )
    for corner in LIBRARIES:
        corner_audit = audit["signoff_corners"]["nom_" + corner]
        if min(corner_audit[k]["slack_ns"] for k in ("setup", "hold")) < 0:
            raise ValueError("unclosed internal paths at " + corner)
    measure_paths(final, libs, out, net, spef, signoff, a.image, report)


def measure_paths(final, libs, out, net, spef, sdc, image, report, digits=5):
    """Measure registered input and output paths with the supplied signoff SDC."""
    capture, launch = report["capture"], report["launch"]
    for corner, digest in LIBRARIES.items():
        lib = unique(libs.glob(f"*_{corner}.lib"))
        if sha(lib) != digest:
            raise ValueError(
                "the Liberty file differs from the pinned PDK at " + corner
            )
        sections = [
            (
                "input",
                f"-from [get_ports {{uio_in[0]}}] -to [get_pins {{{capture}/D}}]",
            ),
            (
                "output",
                f"-from [get_pins {{{launch}/CLK}}] -to [get_ports {{uio_out[1]}}]",
            ),
        ]
        script = [
            f"read_liberty /libdata/{lib.name}",
            f"read_verilog /final/{net.relative_to(final)}",
            f"link_design {TOP}",
            f"read_sdc /constraints/{sdc.name}",
            f"read_spef /final/{spef.relative_to(final)}",
        ]
        for label, path in sections:
            script.extend(
                [
                    f'puts "BEGIN {label}"',
                    f"report_checks {path} -path_delay max "
                    f"-format full_clock_expanded -digits {digits}",
                    f'puts "END {label}"',
                ]
            )
        script.append("exit")
        tcl = out / f"{corner}.tcl"
        tcl.write_text("\n".join(script) + "\n")
        cmd = [
            "docker",
            "run",
            "--rm",
            "--pull",
            "never",
            "--network",
            "none",
            "--cpus",
            "1",
            "-v",
            f"{libs}:/libdata:ro",
            "-v",
            f"{final}:/final:ro",
            "-v",
            f"{sdc.parent}:/constraints:ro",
            "-v",
            f"{out}:/work:ro",
            "--entrypoint",
            "sta",
            image,
            "-no_init",
            "-exit",
            f"/work/{tcl.name}",
        ]
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        (out / f"{corner}.log").write_text(proc.stdout)
        if proc.returncode or re.search(r"^(Error|Fatal)[:\s]", proc.stdout, re.M):
            raise RuntimeError(f"STA failed, see {corner}.log")
        values = {}
        for label, _ in sections:
            part = proc.stdout.split("BEGIN " + label + "\n")[1].split("END " + label)[
                0
            ]
            slack = unique(re.findall(r"([-\d.]+)\s+slack \((?:MET|VIOLATED)\)", part))
            values[label + "_slack_ns"] = float(slack)
        # With period T, T - input_slack includes external input delay, path,
        # setup and capture-clock skew. T - output_slack includes launch skew,
        # clock-to-output path and external output delay. Each path retains its
        # own uncertainty and derates. An arbitrary-phase edge adds up to T
        # beyond the integer capture-to-output cycle count.
        bound = 25 * (report["response_core_cycles"] + 2) - sum(values.values())
        report["corners"][corner] = dict(
            **values,
            liberty=sha(lib),
            upper_bound_ns=round(bound, digits),
            margin_to_100ns=round(100 - bound, digits),
        )
    (out / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["corners"], indent=2))


if __name__ == "__main__":
    main()
