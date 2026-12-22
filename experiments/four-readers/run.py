# SPDX-License-Identifier: Apache-2.0
"""Four independently clocked HX711 readouts at the public pins."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from random import Random
import re
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.build7.blind import run as base

sys.path.insert(0, str(ROOT / "experiments/wire-delay"))
import wire_delay  # noqa: E402
from experiments.build6.bench.views import prepare  # noqa: E402
from tools import protocol_program as p  # noqa: E402

WORDS = (0xAA55AA, 0x923456, 0xC3A596, 0xDB60E2)
PROFILE = "flex-quad-wide-v1"
START = 1_001_000  # ps after negedge. Core rises at +9 ns from this point.
WIRE = 10_000
DEADLINE = 100_000
MANIFEST = ROOT / "results/build7/census/delay-inputs.json"


@dataclass(frozen=True)
class Trial:
    words: tuple = WORDS
    seed: int = 0


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def firmware(word):
    image = [p.out(0), p.direction(2)]  # Ready, DOUT low.
    for byte in word.to_bytes(3, "big"):
        image.append(p.load(p.reverse_byte(byte)))
        image.extend([p.edge_shift(0, 1, 1)] * 8)
    image.extend([p.load(1), p.edge_shift(0, 1, 1)])  # Pulse 25 sets busy.
    image.append(p.jump(len(image), PROFILE))
    require(len(image) == 32, "unexpected reader size")
    return p.validate_words(image, profile=PROFILE, instruction_set="word16-v1")


def check_image():
    # Check the spec in sensor.vh independently of the assembler for all
    # 256 possible arguments to each of the three LOADs.
    for n in range(256):
        word = (n << 16) | ((255 - n) << 8) | (n ^ 85)
        image = [0x1000, 0xB002]
        for byte in word.to_bytes(3, "big"):
            image.append(0x4000 + sum((byte >> i & 1) << (7 - i) for i in range(8)))
            image.extend([0x810C] * 8)
        require(firmware(word) == image + [0x4001, 0x810C, 0x301F], "different readout template")


def pulses(mask, lane, trial):
    # Each reader which sits out the first deadline starts later. Subsequent
    # pulses have different periods and high times. The step is prime to 20.
    t = START if mask & (1 << lane) else START + 241_000 + 47_000 * lane
    rng = Random((trial.seed << 6) + (mask << 2) + lane)
    rotate = rng.randrange(20) if trial.seed else 0
    for n in range(25):
        if n:
            phase = ((3, 7, 11, 17)[lane] * n + lane + mask + rotate) % 20
            t = (t // 20_000 + 43 + (lane * 11 + n * 7 + mask) % 23) * 20_000
            t += 500 + 1000 * phase
            if trial.seed:
                t += rng.randrange(31) * 20_000
            if n == lane + 6:
                t += 1_600_000  # This reader alone pauses in the middle.
        yield t, 1
        yield t + 250_000 + ((13 * n + 17 * lane + mask) % 21) * 10_000, 0


def schedule(mask, trial):
    toggles = {}
    for lane in range(4):
        for t, _ in pulses(mask, lane, trial):
            toggles[t] = toggles.get(t, 0) ^ (1 << lane)
    value = 0
    for t, flip in sorted(toggles.items()):
        value ^= flip
        yield t, value


def inputs(trial):
    text = ""
    for mask in range(16):
        events = list(schedule(mask, trial))
        text += f"{len(events)}\n" + "".join(f"{t} {v:x}\n" for t, v in events)
    files = {"schedule.txt": text.encode()}
    for i, word in enumerate(trial.words):
        files[f"e{i}.hex"] = "".join(f"{w:04x}\n" for w in firmware(word)).encode()
    return files


def compile_model(work, name, files, flags):
    bench = HERE / "readers.sv"
    if name == "timed":
        bench = work / "guarded.sv"
        bench.write_text(wire_delay.instrument((HERE / "readers.sv").read_text(), dut="dut"))
    with (work / f"{name}.log").open("w") as stream:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *flags,
                "-s",
                "readers",
                "-I",
                base.LOADER.parent,
                "-I",
                ROOT / "src",
                "-o",
                work / (name + ".vvp"),
                *files,
                bench,
            ],
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
        )


def build(work, physical):
    rtl = [ROOT / "src" / n for n in base.RTL]
    ram = [ROOT / "test/models/ihp" / n for n in base.RAM]
    for f in rtl + ram + [base.LOADER]:
        require(base.digest(f.read_bytes()) == base.FREEZE["files"][f.name], f.name)
    compile_model(work, "rtl", ram + rtl, ["-DFUNCTIONAL"])
    if not physical:
        return {}
    require(__debug__, "timing adapter needs Python assertions")
    require(base.digest(physical.read_bytes()) == base.FREEZE["physical_zip"], "physical kit")
    base.extract_models(physical, work, True)
    compile_model(
        work, "gates", ram + [work / n for n in (*base.CELLS, base.NET)], ["-DFUNCTIONAL"]
    )
    # Same propagation-only model and hash checks as the matched reader.
    with ZipFile(physical) as outer:
        packet = outer.read("build7-qualification.zip")
    manifest = json.loads(MANIFEST.read_bytes())
    libs = work / "libs"
    with ZipFile(BytesIO(packet)) as z:
        for model in (*base.CELLS, *base.RAM):
            lib = "sg13cmos5l_sram" if model in base.RAM else "sg13cmos5l_stdcell"
            folder = libs / lib / "verilog"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / model).write_bytes((work / model).read_bytes())
        z.extract("final/nl/" + base.NET, work)
        for corner in manifest["views"]:
            (name,) = [p for p in z.namelist() if p.startswith(f"final/sdf/{corner}/")]
            body, n = re.subn(
                rb'(?m)^ \(DATE "[^"]+"\)$', b' (DATE "Sun Dec  6 11:48:49 2026")', z.read(name)
            )
            require(n == 1, "SDF date")
            dest = work / name
            dest.parent.mkdir(parents=True)
            dest.write_bytes(body)
    files, sources, views = prepare(work / "final", libs, work)
    require(manifest == dict(inputs=sources, views=views), "adapted delay models")
    compile_model(work, "timed", files, ["-DTIMED", "-gspecify", "-ginterconnect", "-Tmax"])
    return views


def simulate(work, name, trial):
    folder = work / name
    folder.mkdir()
    for path, body in inputs(trial).items():
        (folder / path).write_bytes(body)
    timed = name.startswith("nom_")
    cmd = ["vvp", "../timed.vvp", f"+SDF=../{name}.sdf"] if timed else ["vvp", f"../{name}.vvp"]
    with (folder / "run.log").open("w") as log:
        wire_delay.run_verified(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=folder, check=True)
    lines = (folder / "run.log").read_text().splitlines()
    require(
        len(lines) >= 2
        and lines[-2].startswith("PASS 16 masks,")
        and "$finish called" in lines[-1],
        "simulator did not complete",
    )
    warnings = lines[:-2]
    require(
        len(warnings) == (3044 if timed else 0)
        and all(
            x.startswith("SDF WARNING:") and x.endswith("TIMINGCHECK not supported.")
            for x in warnings
        ),
        "different simulator diagnostics",
    )
    print(name, "finished", flush=True)
    return (folder / "events.txt").read_bytes()


def generate(work, physical, jobs, trial):
    work.mkdir(parents=True, exist_ok=False)
    views = build(work, physical)
    names = ["rtl", "gates", *sorted(views)] if physical else ["rtl"]
    with ThreadPoolExecutor(jobs) as pool:
        records = dict(zip(names, pool.map(lambda n: simulate(work, n, trial), names)))
    saved = work / "captures.zip"
    with ZipFile(saved, "x") as z:
        for path, body in inputs(trial).items():
            z.writestr(ZipInfo(path), body, compress_type=ZIP_DEFLATED, compresslevel=9)
        for name, body in records.items():
            z.writestr(ZipInfo(name + ".txt"), body, compress_type=ZIP_DEFLATED, compresslevel=9)
    return saved


def parse(raw):
    """Keep each wire's edge separately, including coincident changes on different wires."""
    runs = []
    ended = True
    for line in raw.decode("ascii").splitlines():
        columns = line.split()
        if columns[0] == "run":
            require(
                ended and columns == ["run", f"{len(runs):x}", "0", "0", "0", "0", "aa"],
                "not all four readers ready",
            )
            traces = {key: [[] for _ in range(4)] for key in "LAPD"}
            levels = dict.fromkeys(traces, 0)
            ended, last = False, 0
            continue
        stamp, tag, level = columns
        when, value = int(stamp), int(level, 16)
        require(not ended and when >= last and 0 <= value < 16, "event order")
        last = when
        if tag == "E":
            require(
                levels == {"L": 0, "A": 0, "P": 15, "D": 15} and value == 15,
                "busy after last pulse",
            )
            runs.append((traces, when))
            ended = True
            continue
        delta = value ^ levels[tag]
        require(delta != 0, "duplicate vector")
        for lane in range(4):
            if delta & (1 << lane):
                traces[tag][lane].append((when, (value >> lane) & 1))
        levels[tag] = value
    require(ended and len(runs) == 16, "missing masks")
    return runs


def check_lane(mask, lane, clocks, pads, returned, functional, trial):
    """The first bit is high on every lane, so a missed or stray clock is visible."""
    require(clocks == list(pulses(mask, lane, trial)), "reader changed")
    require(returned == [(t + WIRE, v) for t, v in pads], "return wire delay")
    bits = [int(v) for v in f"{trial.words[lane]:024b}1"]
    transitions, phases = [], set()
    index = previous = 0
    end = 0
    for n, expected in enumerate(bits):
        (rise, hi), (fall, lo) = clocks[n * 2 : n * 2 + 2]
        require(
            hi == 1 and lo == 0 and rise - end >= 200_000 and 200_000 <= fall - rise <= 50_000_000,
            "clock spacing",
        )
        end = fall
        if 0 < n < 24:
            phases.add(rise % 20_000)
        if expected != previous:
            require(index < len(returned), "missing DOUT transition")
            t, actual = returned[index]
            require(actual == expected, "wrong DOUT transition")
            require(rise + 2 * WIRE < t <= rise + DEADLINE, "reply outside its window")
            # An ideal edge at capture k passes two flops and retires at k+2.
            if functional:
                capture = rise + WIRE + (10_000 - (rise + WIRE)) % 20_000
                require(t == capture + 40_000 + WIRE, "different capture-to-data latency")
            transitions.append((n, t - rise))
            index += 1
            previous = expected
        # Reject even a transient wrong level between sample points.
        if index < len(returned):
            require(returned[index][0] > fall, "unexpected edge before clock fell")
    require(index == len(returned), "extra data edge")
    require(phases == set(range(500, 20_000, 1000)), "missing launch phase")
    return transitions


def inspect(runs, functional, trial):
    intervals = [[] for _ in range(4)]
    first = []
    latest = {"elapsed_ps": 0}
    for mask, (traces, end) in enumerate(runs):
        require(end == max(t[-1][0] for t in traces["L"]) + 500_000, "end time")
        observed = 0
        for lane in range(4):
            launched, arrived, pads, returned = (traces[key][lane] for key in "LAPD")
            require(arrived == [(t + WIRE, v) for t, v in launched], "input wire delay")
            transitions = check_lane(mask, lane, launched, pads, returned, functional, trial)
            intervals[lane].extend(transitions)
            for n, elapsed in transitions:
                if n < 24 and elapsed > latest["elapsed_ps"]:
                    rise = launched[n * 2][0]
                    latest = dict(
                        mask=f"{mask:x}",
                        lane=lane,
                        pulse=n + 1,
                        launch_ps=rise,
                        returned_ps=rise + elapsed,
                        elapsed_ps=elapsed,
                    )
            if returned[0][0] <= START + DEADLINE:
                observed |= 1 << lane
        require(observed == mask, "wrong response to initial clock subset")
        first.append(f"{observed:x}")

    # A one-picosecond miss still has the right value at the falling edge.
    # The other control creates a spurious pulse on a reader which waited.
    for mask, fault, reason in [
        (15, "late", "reply outside its window"),
        (0, "stray", "reply outside its window"),
    ]:
        traces, _ = runs[mask]
        launch, data = traces["L"][3], traces["D"][3].copy()
        if fault == "late":
            data[0] = (START + DEADLINE + 1, 1)
        else:
            data[:0] = [(START + 70_000, 1), (START + 75_000, 0)]
        try:
            check_lane(mask, 3, launch, [(t - WIRE, v) for t, v in data], data, functional, trial)
        except ValueError as error:
            require(str(error) == reason, "negative control rejected for wrong reason")
        else:
            raise ValueError("missed " + fault)
    return dict(
        initial_masks_read="".join(first),
        slowest_data_example=latest,
        data_samples=len(runs) * 4 * 24,
        busy_pulses=len(runs) * 4,
        changes_including_busy=sum(map(len, intervals)),
        data_changes=sum(n < 24 for lane in intervals for n, _ in lane),
        latest_data_ps=[max(t for n, t in lane if n < 24) for lane in intervals],
        latest_busy_ps=[max((t for n, t in lane if n == 24), default=None) for lane in intervals],
        latest_first_bit_ps=[max(t for n, t in lane if n == 0) for lane in intervals],
        rejected=["one picosecond late", "unclocked pulse"],
    )


def verify(saved, physical, trial):
    names = ["rtl"]
    if physical:
        names += ["gates", *sorted(json.loads(MANIFEST.read_bytes())["views"])]
    expected = inputs(trial)
    report = {}
    with ZipFile(saved) as z:
        require(
            sorted(z.namelist()) == sorted([*expected, *(n + ".txt" for n in names)]),
            "capture inventory",
        )
        for file, body in expected.items():
            require(z.read(file) == body, file)
        for name in names:
            traces = parse(z.read(name + ".txt"))
            report[name] = inspect(traces, name in ("rtl", "gates"), trial)
            if name == "rtl":
                reference = traces
            elif name == "gates":
                require(traces == reference, "functional wire traces differ")
            timings = report[name]["latest_data_ps"]
            print(
                name, "first masks", report[name]["initial_masks_read"], "latest data (ps)", timings
            )
    return report


def source_hashes():
    files = (
        [HERE / name for name in ("readers.sv", "three.sv", "run.py", "three.py", "three.txt")]
        + [
            ROOT / "tools/protocol_program.py",
            ROOT / "tools/hardware_profile.py",
            base.LOADER,
            MANIFEST,
            base.HERE / "freeze.json",
            Path(base.__file__),
            ROOT / "experiments/build6/bench/views.py",
            ROOT / "experiments/build6/bench/sram.py",
        ]
        + [ROOT / "src" / name for name in base.RTL]
        + [ROOT / "test/models/ihp" / name for name in base.RAM]
    )
    return {str(f.relative_to(ROOT)): sha256(f.read_bytes()).hexdigest() for f in files}


def record(saved, models, trial):
    return dict(
        models=models,
        words=[f"{word:06x}" for word in trial.words],
        seed=trial.seed,
        zip_sha256=sha256(saved.read_bytes()).hexdigest(),
        sources=source_hashes(),
        simulator=subprocess.check_output(
            ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
        ).splitlines()[0],
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="new simulation folder, otherwise read saved runs")
    cli.add_argument("--physical", type=Path, help="add functional gates and three SDF corners")
    cli.add_argument("--jobs", type=int, default=2)
    cli.add_argument(
        "--words",
        nargs=4,
        default=WORDS,
        type=lambda s: int(s, 16),
        help="four 24-bit hex values, each with a high first bit",
    )
    cli.add_argument(
        "--seed", type=int, default=0, help="vary subsequent clock intervals and phases"
    )
    args = cli.parse_args()
    trial = Trial(tuple(args.words), args.seed)
    if trial.seed < 0 or any(not 0x800000 <= word <= 0xFFFFFF for word in trial.words):
        cli.error("need a nonnegative seed and four words in 800000..ffffff")
    if trial != Trial() and not args.out:
        cli.error("custom trials require --out")
    if args.physical and not args.out:
        cli.error("--physical requires --out")
    check_image()
    saved = HERE / "captures.zip"
    if args.out:
        saved = generate(args.out.resolve(), args.physical, args.jobs, trial)
    results = verify(saved, not args.out or args.physical, trial)
    if args.out:
        base.save(args.out / "results.json", record(saved, results, trial))
    expected = json.loads((HERE / "results.json").read_bytes())
    require(source_hashes() == expected["sources"], "source revision changed")
    if trial == Trial():
        for name, fields in results.items():
            require(fields == expected["models"][name], "different results for " + name)
    if not args.out:
        require(sha256(saved.read_bytes()).hexdigest() == expected["zip_sha256"], "archive")
    print("PASS. 16 masks, 64 readouts per model. Both altered traces rejected per model.")


if __name__ == "__main__":
    main()
