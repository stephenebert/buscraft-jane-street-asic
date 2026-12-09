#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise MAX31855 reply firmware using only the frozen RTL's public ports."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
RTL_HASHES = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}
SOURCES = list(RTL_HASHES) + [
    "LICENSE", "NOTICE", "tools/protocol_program.py", "tools/hardware_profile.py",
    "tools/uart_program.py", "experiments/max31855/plan.md",
    "experiments/max31855/plan.sha256", "experiments/max31855/profiles.json",
    "experiments/max31855/program.py", "experiments/max31855/testbench.v",
    "experiments/max31855/audit.py", "experiments/max31855/run.py",
    "experiments/max31855/README.md", "test/test_max31855_program.py",
    "test/test_max31855_audit.py",
]
MAPS = {0: [5, 0, 7, 2], 1: [1, 4, 3, 6]}
UART_PINS = {0: 1, 1: 7}
CLOCK_NS, HALF, WATCHDOG = 50, 64, 64


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def invoke(command, cwd, log):
    command = list(map(str, command))
    result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=180)
    Path(log).write_text(result.stdout)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {log}")
    return result.stdout


class Stimulus:
    def __init__(self, engine):
        self.mapping = MAPS[engine]
        self.time = 0
        self.ext = 255 & ~(1 << self.mapping[1]) & ~(1 << self.mapping[2])
        self.events = [(0, self.ext)]
        self.cases = []

    def set(self, clocks=0, **pins):
        self.time += clocks * CLOCK_NS
        for name, value in pins.items():
            pin = self.mapping[{"sclk": 1, "cs": 2}[name]]
            self.ext = (self.ext & ~(1 << pin)) | (value << pin)
        if self.events[-1][0] == self.time:
            self.events[-1] = (self.time, self.ext)
        else:
            self.events.append((self.time, self.ext))

    def startup(self):
        self.set(64, cs=1)
        rise = self.time
        self.set(64)
        self.cases.append(dict(name="start_selected", kind="startup_selected",
                               start_ns=0, cs_rise_ns=rise, end_ns=self.time,
                               sample_ns=[]))

    def frame(self, name, abort_index=None, side=None, offset=1):
        self.set(cs=0, sclk=0)
        start, samples = self.time, []
        for index in range(32):
            if index == abort_index and side == "before":
                self.set(HALF-1, cs=1)
                break
            self.set(HALF, sclk=1)
            samples.append(self.time)
            if index == abort_index and side == "after":
                self.set(offset, cs=1)
                break
            self.set(HALF, sclk=0)
        else:
            self.set(HALF, cs=1)
        rise = self.time
        self.set(HALF)
        self.cases.append(dict(name=name, kind="valid" if abort_index is None else "abort",
                               start_ns=start, cs_rise_ns=rise, end_ns=self.time,
                               sample_ns=samples, abort_index=abort_index,
                               abort_side=side, abort_offset_clocks=offset))

    def empty_selection(self):
        self.set(cs=0, sclk=0)
        start = self.time
        self.set(HALF, cs=1)
        rise = self.time
        self.set(HALF)
        self.cases.append(dict(name="zero_clock_selection", kind="abort", start_ns=start,
                               cs_rise_ns=rise, end_ns=self.time, sample_ns=[]))

    def long_idle(self):
        start = self.time
        self.set(17000)
        self.cases.append(dict(name="idle_beyond_deadline", kind="idle", start_ns=start,
                               end_ns=self.time, sample_ns=[]))

    def stall(self, edges):
        self.set(cs=0, sclk=0)
        start, samples = self.time, []
        for i in range(edges):
            self.set(HALF, sclk=1)
            samples.append(self.time)
            if i+1 < edges:
                self.set(HALF, sclk=0)
        elapsed = (self.time-start)//CLOCK_NS
        self.set(17000-elapsed)
        self.cases.append(dict(name=f"stalled_after_{edges}_edges", kind="watchdog",
                               start_ns=start, end_ns=self.time, sample_ns=samples))

    def save(self, folder):
        last, lines = 0, []
        for time, value in self.events:
            lines.append(f"{time-last} {value:02x}\n")
            last = time
        (folder/"stimulus.dat").write_text("".join(lines))
        write(folder/"schedule.json", dict(clock_period_ns=CLOCK_NS,
              half_period_clocks=HALF, duration_ns=self.time, cases=self.cases,
              external_events=[dict(time_ns=t, ext=v) for t, v in self.events]))


def schedule(engine, suite, quick=False, stalled_edges=0):
    s = Stimulus(engine)
    s.startup()
    if suite == "transport":
        s.frame("initial_complete")
        s.empty_selection()
        s.frame("recover_empty")
        indexes = (0, 7, 8, 15, 16, 23, 24, 31) if quick else range(32)
        for index in indexes:
            for side in ("before", "after"):
                s.frame(f"abort_{index}_{side}", index, side)
                s.frame(f"recover_{index}_{side}")
        offsets = (1, 12) if quick else range(1, 13)
        for index in (7, 15, 23, 31):
            for offset in offsets:
                s.frame(f"boundary_{index}_{offset}", index, "after", offset)
                s.frame(f"recover_boundary_{index}_{offset}")
        s.long_idle()
        s.frame("recover_long_idle")
    elif suite == "stall":
        s.frame("healthy_before_stall")
        s.stall(stalled_edges)
    elif suite == "abort_control":
        s.frame("interrupted_no_clock", 0, "before")
        s.frame("recover_interrupted")
    else:
        for i in range(3):
            s.frame(f"complete_{i}")
    return s


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default=shutil.which("iverilog"))
    parser.add_argument("--vvp", default=shutil.which("vvp"))
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--replay-source", type=Path,
                        help="retained source root to execute instead of current checkout")
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error("supply local --iverilog and --vvp executable paths")
    if args.replay_source:
        # Execute the archived runner itself, not current scheduling code with
        # an older source manifest attached to it.
        retained = args.replay_source.resolve()/"experiments/max31855/run.py"
        command = [sys.executable, "-I", "-B", str(retained), "--output", str(args.output.resolve()),
                   "--iverilog", str(Path(args.iverilog).resolve()),
                   "--vvp", str(Path(args.vvp).resolve())]
        if args.quick:
            command.append("--quick")
        raise SystemExit(subprocess.call(command))
    output = args.output.resolve()
    if output.exists():
        parser.error("choose a new output directory; previous evidence is preserved")
    output.mkdir(parents=True)
    source_root = ROOT
    report = dict(schema="max31855-feasibility-v1", status="running", qualification=not args.quick,
                  baseline=BASELINE, simulations=[], negative_controls=[], limits=[
                      "Repeated preloaded digital frame; no conversion/analog model or in-frame host service",
                      "Slowed exclusive-bus contract; not datasheet timing conformance",
                      "RTL only; no Linux/application, routed/SDF, electrical or silicon measurement",
                      "Local installed tools; not a fresh dependency installation"])
    try:
        plan_hash = (source_root/"experiments/max31855/plan.sha256").read_text().split()[0]
        assert sha(source_root/"experiments/max31855/plan.md") == plan_hash, "plan changed"
        snapshot = output/"source"
        for name in SOURCES:
            dest = snapshot/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_root/name, dest)
        manifest = {name: sha(snapshot/name) for name in SOURCES}
        assert all(manifest[n] == h for n, h in RTL_HASHES.items()), "frozen RTL changed"
        write(output/"source-manifest.json", manifest)
        report.update(source_hashes=manifest, plan_sha256=plan_hash,
                      source_manifest_sha256=sha(output/"source-manifest.json"))
        report["tools"] = {}
        for name, executable in (("iverilog", args.iverilog), ("vvp", args.vvp), ("python", sys.executable)):
            p = Path(executable).resolve()
            record = dict(path=str(p), sha256=sha(p))
            inner = p.parent.parent/"libexec"/p.name
            if inner.exists():
                record["inner_sha256"] = sha(inner)
            report["tools"][name] = record
        invoke([args.iverilog, "-V"], output, output/"iverilog-version.log")
        invoke([args.vvp, "-V"], output, output/"vvp-version.log")
        code = ('import sys,json;sys.path.insert(0,sys.argv[1]);'
                'from experiments.max31855.program import assembled_program;'
                'from tools.uart_program import uart_program;'
                'p=assembled_program(int(sys.argv[2]));'
                'u=uart_program(b"BC",128,"flex-v3");u[-1]=0x3001;'
                'print(json.dumps(dict(words=p.words,labels=p.labels,uart=u)))')
        profiles = json.loads((snapshot/"experiments/max31855/profiles.json").read_text())
        raw_values = {p["name"]: int(p["raw_word"], 16) for p in profiles}
        raw_values.update(alternating_a=0xaaaaaaaa, alternating_5=0x55555555, stall=0xa55aa55a)
        programs, labels = {}, {}
        for name, word in raw_values.items():
            data = json.loads(invoke([sys.executable, "-I", "-B", "-c", code, snapshot, word],
                                    output, output/(name+"-assembly.json")))
            programs[name], labels[name] = data["words"], data["labels"]
        programs["uart"] = data["uart"]
        # Wrong firmware is run against the unmodified expected stimulus/result.
        programs["clear_fault"] = list(programs["open"])
        pc = labels["open"]["byte1_load"]
        programs["clear_fault"][pc] &= ~0x80  # D16 is the reversed second byte's MSB.
        programs["wrong_order"] = list(programs["room"])
        for i in range(4):
            pc = labels["room"][f"byte{i}_load"]
            raw_byte = (raw_values["room"] >> (24-8*i)) & 255
            programs["wrong_order"][pc] = (programs["wrong_order"][pc] & 0xff00) | raw_byte
        programs["no_cs_checks"] = list(programs["alternating_a"])
        for name, pc in labels["alternating_a"].items():
            if name.startswith("active_cs_"):
                programs["no_cs_checks"][pc] = 0x2000
        programs["no_watchdog"] = list(programs["stall"])
        programs["no_watchdog"][labels["stall"]["selected_limit"]] = 0xe000
        for name, words in programs.items():
            assert 0 < len(words) <= 128, "program does not fit: "+name
            (output/(name+".hex")).write_text("".join(f"{w:04x}\n" for w in words))
        report["programs"] = {name: dict(words=len(words), sha256=sha(output/(name+".hex")))
                              for name, words in programs.items()}
        compiler = [args.iverilog, "-g2012", "-s", "max31855_tb", "-o", output/"test.vvp"]
        compiler += [snapshot/name for name in list(RTL_HASHES)+["experiments/max31855/testbench.v"]]
        report["compile_command"] = list(map(str, compiler))
        invoke(compiler, output, output/"compile.log")
        sys.path.insert(0, str(snapshot))
        audit = importlib.import_module("experiments.max31855.audit")

        def run(name, image, raw_name, engine, phase, suite, stalled_edges=0, alone=False):
            folder = output/name
            folder.mkdir()
            stimulus = schedule(engine, suite, args.quick, stalled_edges)
            stimulus.save(folder)
            cmd = [args.vvp, output/"test.vvp", f"+OUT={folder}", f"+PROGRAM={output/(image+'.hex')}",
                   f"+STIMULUS={folder/'stimulus.dat'}", f"+ENGINE={engine}",
                   f"+SENSOR_WORDS={len(programs[image])}", f"+UART_WORDS={len(programs['uart'])}",
                   f"+ALONE={int(alone)}", f"+PHASE={phase}"]
            invoke(cmd, output, folder/"simulation.log")
            meta = json.loads((folder/"observed.json").read_text())
            profile = next((p for p in profiles if p["name"] == raw_name), None)
            fields = None if profile is None else {k: v for k, v in profile.items()
                                                  if k not in ("name", "raw_word")}
            meta.update(engine=engine, mapping=MAPS[engine], uart_pin=UART_PINS[engine],
                        raw_word=raw_values[raw_name], expected_fields=fields, watchdog=WATCHDOG,
                        phase_ns=phase, alone=alone, image=image, suite=suite)
            write(folder/"meta.json", meta)
            result = None if alone else audit.audit_run(folder)
            if result is not None:
                write(folder/"audit.json", result)
            record = dict(name=name, image=image, expected_profile=raw_name, engine=engine,
                          phase_ns=phase, suite=suite, stalled_edges=stalled_edges, alone=alone,
                          command=list(map(str, cmd)), audit=result, cases=len(stimulus.cases),
                          trace_sha256=sha(folder/"trace.csv"))
            report["simulations"].append(record)
            write(output/"result.json", report)
            return folder, record

        engines, phases = ((0,), (1,)) if args.quick else ((0, 1), (1, 13, 27, 49))
        for engine in engines:
            for phase in phases:
                print(f"engine {engine}, phase {phase}: running paired cases", flush=True)
                specs = [(p["name"], "profile", 0) for p in (profiles[:1] if args.quick else profiles)]
                specs += [(p, "transport", 0) for p in ("alternating_a", "alternating_5")]
                specs += [("stall", "stall", n) for n in ((8,) if args.quick else (0,8,16,24,31))]
                for image, suite, edges in specs:
                    name = f"e{engine}-p{phase}-{image}-{edges}"
                    folder, record = run(name, image, image, engine, phase, suite, edges)
                    reference, _ = run(name+"-isolated", image, image, engine, phase, suite, edges, True)
                    comparison = audit.compare_uart([reference, folder])
                    write(folder/"uart-comparison.json", comparison)
                    record["uart_comparison"] = comparison
                    write(output/"result.json", report)
                    assert record["audit"]["passed"], f"sensor audit failed: {folder}"
                    assert comparison["passed"], f"UART comparison failed: {folder}"
        for image, expected, suite, code_expected in [
            ("clear_fault", "open", "profile", "reply_bits"),
            ("wrong_order", "room", "profile", "reply_bits"),
            ("no_cs_checks", "alternating_a", "abort_control", "release_deadline"),
            ("no_watchdog", "stall", "stall", "watchdog_fault_timing"),
        ]:
            folder, record = run("control-"+image, image, expected, 0, 1, suite)
            codes = [e["code"] for e in record["audit"]["errors"]]
            detected = not record["audit"]["passed"] and code_expected in codes
            report["negative_controls"].append(dict(name=image, detected=detected,
                                                    required_error=code_expected, errors=codes))
            write(output/"result.json", report)
            assert detected, "wrong control not detected for intended reason: "+image
        assert all(sha(source_root/n) == h for n,h in manifest.items()), "source changed during run"
        report["status"] = "passed"
        report["source_unchanged"] = True
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        write(output/"result.json", report)
    print(json.dumps(dict(status=report["status"], qualification=report["qualification"],
                         output=str(output), simulations=len(report["simulations"]),
                         detected_controls=len(report["negative_controls"]))))


if __name__ == "__main__":
    main()
