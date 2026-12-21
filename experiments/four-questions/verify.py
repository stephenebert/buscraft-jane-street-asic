# SPDX-License-Identifier: Apache-2.0
"""Decode the connector recordings independently of the testbench and firmware."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def settle(raw):
    # Collapse only simulator delta cycles, never distinct timestamps.
    prev = None
    for line in raw.splitlines():
        t, phase, outside, pins, oe = line.split()
        row = (int(t), int(phase), int(outside, 16), int(pins, 16), int(oe, 16))
        if prev is not None:
            require(row[0] >= prev[0], "time ran backwards")
            if row[0] != prev[0]:
                yield prev
        prev = row
    if prev is not None:
        yield prev


def byte(bits):
    require(len(bits) == 8, "partial byte")
    return sum(bit << (7 - i) for i, bit in enumerate(bits))


def function(cable, x):
    # Nibble j maps output j to a signed source. Interpret the printed hex,
    # most significant output first.
    return byte([((x >> (n & 7)) & 1) ^ (n >> 3) for n in (int(c, 16) for c in cable)])


def spi(rows, teacher):
    clk, cs, data, reply = (4, 8, 1, 2) if teacher else (64, 128, 16, 32)
    before = cs
    frame = None
    result = []
    for t, phase, host, pins, oe in rows:
        if before & cs and not pins & cs:
            require(frame is None and not pins & clk, "bad select")
            frame = []
        if not before & clk and pins & clk:
            require(frame is not None and not pins & cs, "clock outside select")
            if teacher:
                require(oe == 13, "teacher port direction")
            else:
                require(oe == (32 if len(frame) >= 8 else 0), "client MISO direction")
            frame.append(int(bool(pins & (data if len(frame) < 8 else reply))))
        if not before & cs and pins & cs:
            require(frame is not None and len(frame) == 16 and not pins & clk, "SPI length")
            result.append((byte(frame[:8]), byte(frame[8:])))
            frame = None
        before = pins
    require(frame is None, "unfinished select")
    return result


def i2c(rows):
    # Check SDA and its output enable at every rising edge. A STOP adds one
    # clock after the two bytes. A valid transfer must end with that STOP.
    last = 0x60
    active = None
    transfers = []
    for t, phase, host, pins, oe in rows:
        if last & 64 and pins & 64 and (last ^ pins) & 32:
            if not pins & 32:
                require(active is None and not oe, "invalid START")
                active = []
            else:
                require(
                    active is not None and len(active) == 19 and active[-1] == (0, 0),
                    "invalid STOP",
                )
                transfers.append(active[:-1])
                active = None
        if pins & 64 and not last & 64:
            require(active is not None, "unframed SCL")
            active.append(((pins >> 5) & 1, oe))
        last = pins
    require(active is None and len(transfers) % 2 == 0, "partial I2C request")
    out = []
    for i in range(0, len(transfers), 2):
        pair = []
        for read, frame in enumerate(transfers[i : i + 2]):
            require(byte([b for b, _ in frame[:8]]) == 0x54 + read, "wrong I2C address")
            require(all(d == 0 for _, d in frame[:8]) and frame[8] == (0, 32), "address ACK")
            require(
                all(d == (32 if read and not b else 0) for b, d in frame[9:17]),
                "I2C data ownership",
            )
            require(frame[17] == ((1, 0) if read else (0, 32)), "missing ACK or NACK")
            pair.append(byte([b for b, _ in frame[9:17]]))
        out.append(tuple(pair))
    return out


def decode(case, rows):
    cable, errors, n, m, offset, step, phase = case
    cable = f"{cable:08x}"
    require(
        len(cable) == 8 and {int(c, 16) & 7 for c in cable} == set(range(8)),
        "not a signed permutation",
    )
    require(n in range(1, 257) and m in range(257) and step % 2 == 1, "invalid coverage")
    by_stage = {i: [] for i in range(1, 5)}
    previous = 1
    for r in rows:
        t, stage, host, pins, oe = r
        require(stage in (previous, previous + 1) and not ((host ^ pins) & ~oe), "pins or stage")
        previous = stage
        require(oe & ~(13 if stage == 1 else 32) == 0, "extra output")
        if stage == 4:
            require(
                not (pins & oe) and (not (pins & 64) or (host & oe) == oe),
                "SDA driven high or overlapping ACK at sampling",
            )
        if stage >= 2:
            require((pins & 15) == (8 if stage == 2 else 10), "teacher still active")
        by_stage[stage].append(r)
    require(previous == (4 if m else 2) and by_stage[1][-1][-1] == 0, "missing disconnect")
    probes = spi(by_stage[1], True)
    questions = [0, 170, 204, 240]
    if errors != 0x11000000:
        require(0 <= errors < 2**32 and errors.bit_count() <= 1, "error budget")
        if errors:
            questions.append(questions[(errors.bit_length() - 1) // 8])
    else:
        require(cable == "76543210" and n == 256 and not m, "negative control")
    require([x for x, _ in probes] == questions, "unexpected probe order or wrong retry")
    for i, (x, y) in enumerate(probes):
        require(y == function(cable, x) ^ ((errors >> (8 * i)) & 255), "wrong teacher response")
    spi_records = spi(by_stage[2], False)
    bus_records = i2c(by_stage[4])
    different = []
    for port, count, pairs in (("spi", n, spi_records), ("i2c", m, bus_records)):
        require(len(pairs) == count, "wrong response count")
        for i, (x, y) in enumerate(pairs):
            index = i if port == "spi" else 255 - i
            require(x == (offset + index * step) % 256, "wrong host sequence")
            if y != function(cable, x):
                different.append(x)
            if errors == 0x11000000:
                require(y == function("76503214", x), "expected swapped wires 0 and 4")
    require(len(different) == (128 if errors == 0x11000000 else 0), "wrong replacement reply")
    return dict(
        questions=[f"{x:02X} {y:02X}" for x, y in probes],
        spi=n,
        i2c=m,
        wrong=len(different),
        last_teacher_event_ps=by_stage[1][-1][0],
        answers_sha256=hashlib.sha256(bytes(y for _, y in spi_records + bus_records)).hexdigest(),
    )


def replay(label, case, data):
    rows = list(settle(data))
    observed = decode(case, rows)
    if label == "rtl-demo":
        # Damage only the capture. Independently catch changes on each bus.
        for mode in [1, 2, 4]:
            copy = rows.copy()
            pos = next(
                i
                for i, r in enumerate(rows)
                if i > 0
                and r[1] == mode
                and (r[3] & (4 if mode == 1 else 64))
                and not rows[i - 1][3] & (4 if mode == 1 else 64)
                and (r[4] == 32 if mode != 1 else r[4] == 13)
            )
            t, s, h, v, d = copy[pos]
            if mode == 1:
                copy[pos] = (t, s, h, v ^ 1, d)
            elif mode == 2:
                copy[pos] = (t, s, h, v ^ 32, d)
            else:
                copy[pos] = (t, s, h, v | 32, 0)
            try:
                decode(case, copy)
            except ValueError:
                continue
            raise ValueError(f"missed stage {mode} mutation")
    return observed


def report(cases, get):
    results = {}
    for label, case in cases.items():
        data = get(label)
        results[label] = dict(replay(label, case, data), sha256=hashlib.sha256(data).hexdigest())
    for label, obs in results.items():
        kind, suffix = label.split("-", 1)
        if label == "rtl-same-19":
            require(obs == results["rtl-demo"], "same run produced a different trace")
        if suffix.startswith("same-"):
            require(
                obs["answers_sha256"] == results["rtl-demo"]["answers_sha256"],
                "single error changed the replies",
            )
        if kind == "rtl":
            continue
        ref = results["rtl-" + suffix]
        if kind == "gates":
            require(obs["sha256"] == ref["sha256"], f"{label} pin trace differs from RTL")
        for key in ["questions", "spi", "i2c", "answers_sha256", "wrong"]:
            require(obs[key] == ref[key], f"{label} disagrees on {key}")
    return results


def inventory(known):
    return (
        {"rtl-" + k for k in known}
        | {"gates-" + k for k in ("demo", "clean", "two-errors", "flip-00", "flip-31")}
        | {"fast-demo", "typ-demo", "slow-demo"}
    )


def inputs():
    from run import base

    return {
        "bench_sha256": hashlib.sha256((HERE / "bench.sv").read_bytes()).hexdigest(),
        "qualification_zip_sha256": base.FREEZE["qualification_zip"],
        "delay_inputs_sha256": hashlib.sha256(
            (HERE.parents[1] / "results/build7/census/delay-inputs.json").read_bytes()
        ).hexdigest(),
    }


def check_folder(folder, export=None):
    from run import cases, code, diagnostics

    programs = code()
    hashes = {f: hashlib.sha256(b.encode()).hexdigest() for f, b in programs.items()}
    require(hashes == json.loads((folder / "hashes.json").read_text()), "changed firmware")
    known = dict(cases())
    configs = {}
    for config in sorted(folder.glob("*/case.txt")):
        key = config.parent.name
        view = key.split("-", 1)[0]
        sdf = None
        if view in ("fast", "typ", "slow"):
            (sdf,) = (folder / "sdf").glob(f"*_{view}_*.sdf")
        diagnostics(config.parent / "run.log", key, sdf)
        parts = config.read_text().split()
        require(
            list(map(int, parts[:5])) == [len(b.splitlines()) for b in programs.values()],
            "bad image length",
        )
        for name, expected in programs.items():
            require((config.parent / name).read_text() == expected, "per-case firmware changed")
        config_data = (int(parts[5], 16), int(parts[6], 16), *map(int, parts[7:]))
        if key != "rtl-custom":
            require(known[key.split("-", 1)[1]] == config_data, "different stimuli")
        configs[key] = config_data
    require(configs, "no runs")

    def read(key):
        return (folder / key / "trace.txt").read_bytes()

    results = report(configs, read)
    print(
        "PASS",
        len(results),
        "captures;",
        sum(x["spi"] for x in results.values()),
        "SPI,",
        sum(x["i2c"] for x in results.values()),
        "I2C, including controls",
    )
    if export:
        export.mkdir(exist_ok=True)
        require(set(configs) == inventory(known), "expected complete run")
        with ZipFile(export / "pins.zip", "w", ZIP_DEFLATED, compresslevel=9) as z:
            for label in results:
                z.writestr(label + ".txt", read(label))
        portable = {"inputs": inputs(), "images": hashes, "cases": configs, "results": results}
        (export / "record.json").write_text(json.dumps(portable, indent=2, sort_keys=True) + "\n")


def offline():
    from run import cases, code

    archive = json.loads((HERE / "record.json").read_text())
    require(
        archive["images"]
        == {f: hashlib.sha256(b.encode()).hexdigest() for f, b in code().items()},
        "firmware hash",
    )
    known = dict(cases())
    require(archive["inputs"] == inputs(), "changed bench or qualification inputs")
    require(set(archive["cases"]) == inventory(known), "case inventory")
    for key, c in archive["cases"].items():
        require(tuple(c) == known[key.split("-", 1)[1]], key)
    with ZipFile(HERE / "pins.zip") as z:
        require(
            sorted(z.namelist()) == sorted(k + ".txt" for k in archive["cases"]),
            "unexpected files in pin archive",
        )
        got = report(archive["cases"], lambda k: z.read(k + ".txt"))
    require(got == archive["results"], "record mismatch")
    print("PASS: 79 pin captures. Four clean probes, five after one bad bit.")
    print(
        "RTL: all 32 error positions sampled. All 256 inputs checked on each interface in the long run."
    )
    print(
        "All three delay corners and functional gates match the demo replies. Three altered traces rejected."
    )
    print("Two flips fooled the learner on 128/256 bytes, on both RTL and gates.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.run:
        check_folder(args.run, args.export)
    else:
        offline()
