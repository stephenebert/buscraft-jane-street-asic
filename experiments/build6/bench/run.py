# SPDX-License-Identifier: Apache-2.0
"""Run the public four-engine virtual bench with RTL or extracted gate delays."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import re
import subprocess

from examples.build6.run import CASES, REQUESTS, programs
from examples.build6.decode import require
from .decode import check
from .views import MACRO, digest, prepare
from .sram import propagation_only_macro_checks, sdf_outputs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIXTURES = ROOT / "experiments/hx711_timing"
FLAGS = ["-gspecify", "-ginterconnect", "-Tmax"]


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def compile_tb(binary, top, sources, options):
    with binary.with_suffix(".log").open("w") as log:
        subprocess.run(["iverilog", "-g2012", *options, "-s", top, "-I", FIXTURES,
                        "-o", binary, *sources], stdout=log, stderr=subprocess.STDOUT, check=True)


def run_checked(directory, args, expected=0, negative=False):
    with (directory/"run.log").open("w") as log:
        p = subprocess.run(["vvp", *args], cwd=directory, stdout=log,
                           stderr=subprocess.STDOUT, timeout=1800)
    log = (directory/"run.log").read_text()
    lines = log.splitlines()
    unexpected = [s for s in lines if re.search(r"warning|error|unable to|not found", s, re.I)
                  and not s.endswith("TIMINGCHECK not supported.")]
    require(not unexpected, f"{directory} unexpected diagnostics {unexpected[:2]}")
    require(sum(s.endswith("TIMINGCHECK not supported.") for s in lines) == expected,
            f"{directory} unsupported section count")
    if negative:
        require(p.returncode != 0 and "target output timing" in log, "late control failed to fire")
    else:
        require(p.returncode == 0 and "PASS" in log, f"{directory} simulation failed")
    return log


def check_macros(out, final, sources):
    directory = out/"macro"
    directory.mkdir()
    binary = directory/"probe.vvp"
    compile_tb(binary, "sram_model_smoke", [*sources[:2], HERE/"macro_tb.sv"], FLAGS)
    results = {}
    for path in sorted((final/"sdf").glob("*/*.sdf")):
        header, *cells = path.read_text().split("\n (CELL\n")
        memories = [c for c in cells if c.startswith(f'  (CELLTYPE "{MACRO}")')]
        require(len(memories) == 5, "five extracted memories required")
        for cell in memories:
            key = path.parent.name+"."+re.search(r"\(INSTANCE ([^)]+)\)", cell)[1]
            probe = re.sub(r"\(INSTANCE [^)]+\)", "(INSTANCE mem)", cell)
            # A final CELL also contains the closing parenthesis of DELAYFILE.
            close = "" if cell == cells[-1] else "\n)\n"
            sdf = sdf_outputs(header+"\n (CELL\n"+probe+close)
            require(sdf.count("(") == sdf.count(")"), "unbalanced SRAM view")
            (directory/"macro.sdf").write_text(propagation_only_macro_checks(sdf)[0])
            log = subprocess.check_output(["vvp", binary], cwd=directory,
                                          stderr=subprocess.STDOUT, text=True)
            require("SDF ERROR" not in log and "SDF WARNING" not in log, "macro annotation")
            events = re.findall(r"BIT\s+(\d+) ([01]) ([.\d]+)", log)
            paths = re.findall(r"\(IOPATH A_CLK A_DOUT\[(\d+)\] \(([^()]+)\) \(([^()]+)\)\)", cell)
            require(sorted(int(b) for b, _, _ in paths) == list(range(16)), "macro pin list")
            results[key] = []
            for bit, rise, fall in paths:
                for edge, base, delay in (("1", 87.5, rise), ("0", 137.5, fall)):
                    measured, = [float(t)-base for b, e, t in events
                                 if (b, e) == (bit, edge) and base < float(t) < base+15]
                    expected = float(delay.split(":")[-1])
                    require(abs(measured-expected) < 0.00501, "macro propagation mismatch")
                    results[key].append([int(bit), int(edge), round(measured, 3), expected])
    require(len(results) == 15, "all five macros at each view")
    save(directory/"results.json", results)
    return sum(map(len, results.values()))


def peer(directory, binary, options, skipped, jobs):
    def one(name):
        dest = directory/name
        dest.mkdir()
        images = programs(stale_once=name == "stale", wrong_address=name == "wrong-address")
        require(list(map(len, images)) == [53, 72, 36, 29], "image lengths changed")
        for i, words in enumerate(images):
            (dest/f"e{i}.hex").write_text("".join(f"{word:04x}\n" for word in words))
        (dest/"requests.hex").write_text("".join(f"{b:02x}\n" for b in REQUESTS))
        run_checked(dest, [binary, *options], skipped)
        return name, {p.name:digest(p) for p in sorted(dest.iterdir()) if p.suffix in (".csv", ".hex")}

    with ThreadPoolExecutor(jobs) as pool:
        hashes = dict(pool.map(one, CASES))
    return {"decoded":check(directory), "sha256":hashes}


def alternating(directory, binary, options, skipped, negative=False):
    dest = directory/("added-delay" if negative else "alternating")
    dest.mkdir()
    trace = dest/"samples.csv"
    image = HERE/"alternating.hex"
    require(digest(image) == "c17f9c6736b50152ed70e96431e52fbbbf61373c5f40560afd478062cea77ccb", "image")
    run_checked(dest, [binary, f"+HEX={image}", "+WORDS=23", "+FRAMES=25", "+REPEAT_WORD",
                       f"+CSV={trace}", *options], skipped, negative)
    with trace.open() as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 625, "sample count")
    for i, row in enumerate(rows):
        frame, pulse = divmod(i, 25)
        expected = str(1-pulse%2)
        require((int(row["frame"]), int(row["pulse"]), int(row["phase_ns"])) ==
                (frame, pulse+1, (pulse+7*frame)%25), "phase schedule")
        require(row["expected"] == row["late_low"] == expected, "late sample")
        require(row["at_100ns"] in ("0", "1") and float(row["transition_delay_ns"]) > 0,
                "missing transition or unknown value")
    misses = sum(r["at_100ns"] != r["expected"] for r in rows)
    require(bool(misses) == negative, "deadline control")
    return dict(samples=625, misses=misses, late_misses=0, sha256=digest(trace),
                max_ns=max(float(r["transition_delay_ns"]) for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--final", type=Path)
    parser.add_argument("--libs", type=Path)
    parser.add_argument("--parallel-fixtures", action="store_true",
                        help="run alternating, late control and peer jobs concurrently")
    parser.add_argument("--case-jobs", type=int, choices=(1, 2, 3), default=1,
                        help="concurrent peer cases per corner")
    args = parser.parse_args()
    if bool(args.final) != bool(args.libs) or not __debug__:
        parser.error("supply both --final and --libs for a routed run and leave Python assertions enabled")
    out = args.out.resolve()
    out.mkdir(parents=True)
    bench = out/"peer.vvp"
    if not args.final:
        models = sorted((ROOT/"test/models/ihp").glob("RM_IHPSG13_1P_*.v"))
        rtl = [ROOT/"src"/n for n in ("flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v")]
        compile_tb(bench, "peer_tb", [*models, *rtl, HERE/"peer_tb.sv"], ["-DFUNCTIONAL"])
        save(out/"rtl.json", peer(out, bench, [], 0, args.case_jobs))
        print("PASS RTL virtual bench")
        return

    final = args.final.resolve()
    sources, inputs, views = prepare(final, args.libs.resolve(), out)
    inputs["annotate.v"] = digest(ROOT/"experiments/prepared_bit/annotate.v")
    for source in ("decode.py", "firmware.py", "run.py"):
        inputs["serial/"+source] = digest(ROOT/"examples/build6"/source)
    inputs.update({p.name:digest(p) for p in [*HERE.glob("*.py"), *HERE.glob("*.sv"),
                   HERE/"alternating.hex", FIXTURES/"target_tb.v", FIXTURES/"loader_tasks.vh"]})
    save(out/"inputs.json", {"sources":inputs, "corners":views})
    probes = check_macros(out, final, sources)
    print("PASS", probes, "SRAM propagation checks", flush=True)
    compile_tb(bench, "peer_tb", [*sources, HERE/"peer_tb.sv"], FLAGS)
    fixture = out/"target_tb.v"
    fixture.write_text((FIXTURES/"target_tb.v").read_text().replace(
        "tt_um_stephen_ebert_flex dut", "tt_um_stephen_ebert_flex6 dut"))
    for delay in (10, 20):
        compile_tb(out/f"hx{delay}.vvp", "hx711_target_fixture",
                   [*sources, fixture, ROOT/"experiments/prepared_bit/annotate.v"],
                   [*FLAGS, "-s", "annotate", "-P", "hx711_target_fixture.INPUT_DELAY_NS=10",
                    "-P", f"hx711_target_fixture.OUTPUT_DELAY_NS={delay}"])

    def corner(name):
        directory = out/name
        directory.mkdir()
        options = [f"+SDF={out/(name+'.sdf')}"]
        skipped = views[name]["skipped_sections"]
        with ThreadPoolExecutor(3 if args.parallel_fixtures else 1) as tasks:
            nominal = tasks.submit(alternating, directory, out/"hx10.vvp", options, skipped)
            if "_slow_" in name:
                control = tasks.submit(alternating, directory, out/"hx20.vvp", options, skipped, True)
            concurrent = tasks.submit(peer, directory, bench, options, skipped, args.case_jobs)
            result = {"alternating": nominal.result()}
            if "_slow_" in name:
                result["extra_10ns_return"] = control.result()
            print(name, result, flush=True)
            result.update(concurrent.result())
        save(directory/"decoded.json", result)
        print("PASS", name, "concurrent peer cases", flush=True)
        return name, result

    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(corner, views))
    save(out/"verified.json", {"macro_probes":probes, "inputs":digest(out/"inputs.json"), "corners":results})


if __name__ == "__main__":
    main()
