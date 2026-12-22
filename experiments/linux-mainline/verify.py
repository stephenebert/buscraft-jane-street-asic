# SPDX-License-Identifier: Apache-2.0
"""Read the mainline captures and compare them with the two 7.3.8 studies."""

import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

if sys.version_info < (3, 10) or not __debug__:
    sys.exit("Run with Python 3.10 or later, without -O.")

HERE = Path(__file__).resolve().parent
DRAW = HERE.parent / "twelve-drivers"
MATRIX = HERE.parents[1] / "evidence/linux-evidence.zip"
PACK = HERE / "adapter/recordings.zip"
COMMIT = "c912c0c963de8cfd561de2f7711a06eb3a623f6c"
SIX = {"ds1621", "lm77", "lm63", "adm1025", "lm95241", "ad7414"}
# The original decoders reconstruct bus traffic before looking at the guest result.
for path, expected in (
    (MATRIX, "43b5829163ee07284eea4e6055d918c7f51d757035ca763f080c3435a0821b18"),
    (DRAW / "recordings.zip", "f452039f11c63295406e0b2d74aed72484426de153686f27fe0638093e2dd97f"),
    (PACK, "47a6ce38088ea4c309e01be403a1d0e7f1ed127dfbfbf162fc23248dd10da638"),
    (
        HERE / "drivers/controls.patch",
        "fb4097896bf0d83cc251d64d2991ef51bb398805aadb5c2125e491142cfec2cd",
    ),
):
    if sha256(path.read_bytes()).hexdigest() != expected:
        sys.exit(f"Unexpected SHA-256 for {path.name}")

sys.path[:0] = [str(MATRIX / "linux-evidence/matrix"), str(DRAW)]
import pincheck  # noqa: E402
import verify as twelve  # noqa: E402


def check_build(z):
    assert z.read("kernel/COMMIT").decode().strip() == COMMIT
    stock = z.read("kernel/stock/.config")
    assert stock == z.read("kernel/control/.config") and b"CONFIG_HZ=100\n" in stock
    assert b"SENSORS_DS620" not in stock
    assert z.read("kernel/stock/stock-source.sha256") == z.read("kernel/control/stock-source.sha256")
    hashes = {}
    for label in ("stock", "control"):
        directory = f"kernel/{label}/"
        files = z.read(directory + label + "-source.sha256").decode().splitlines()
        hashes[label] = {p: h for h, p in (line.split() for line in files)}
        assert len(hashes[label]) == 254
        for line in (HERE / "drivers" / f"{label}-source.sha256").read_text().splitlines():
            assert line in files
        log = z.read(directory + "build.log")
        assert b"/archive/linux.tar: OK" in log
        assert all(line in log for line in z.read(directory + "SHA256SUMS").splitlines())
        assert sha256(stock).hexdigest().encode() + b"  .config" in log
    assert hashes["stock"].keys() == hashes["control"].keys()
    changed = {p for p in hashes["stock"] if hashes["stock"][p] != hashes["control"][p]}
    assert changed == {f"drivers/hwmon/{d}.c" for d in SIX}


def samples(log):
    rows = [s for s in log.decode().splitlines() if s.startswith("MATRIX_SAMPLE")]
    result = []
    for i, line in enumerate(rows, 1):
        match = twelve.SAMPLE.fullmatch(line)
        assert match and int(match[1]) == i, line
        error, raw = int(match[2]), match[3]
        assert (error == 0) == (raw is not None)
        result.append((error, None if raw is None else int(raw)))
    return result


def check_matrix(case, read, prior, log, driver, errno, values, control):
    # pincheck takes a directory. Give it only the two known data files.
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / f"{driver}-{errno}"
        folder.mkdir()
        for name in ("pins.csv", "exchanges.jsonl"):
            (folder / name).write_bytes(read(name))
        report = pincheck.verify(folder)
    assert report["address_nacks"] == 1 and report["alarms"] == report["expected_alarms"], case
    assert all(read(f) == prior(f) for f in ("target.hex", "watch.hex")), case
    assert len(values) == (13 if driver == "sht4x" else 11), case
    assert b"MATRIX_GUEST_COMPLETE" in log and b"MATRIX_GUEST_EXIT 0" in log, case
    assert b"MATRIX_DRIVER " + driver.encode() in log.splitlines(), case
    assert (
        re.findall(rb"MATRIX_ATTRIBUTE (\S+)", log)
        == re.findall(rb"MATRIX_ATTRIBUTE (\S+)", prior("linux-console.log"))
        != []
    ), case
    if control or driver not in SIX:
        assert values[7] == (errno, None), case
    else:
        want = {
            "ds1621": -438 if errno == 121 else 0,
            "lm77": -7500 if errno == 121 else 0,
            "ad7414": 28000,
        }
        assert values[7] == (0, want.get(driver, -1000 * errno)), case
        if driver in ("ds1621", "lm77"):
            assert values[5] == (0, 0) and values[8] == (0, 28000 if driver == "ds1621" else 32000)
    return report["alarms"]


def check_draw(case, read, log, driver, arm, values, tx):
    first = DRAW / "first" / driver
    item = json.loads((first / "entry.json").read_bytes())
    assert read("watch.hex") == (first / "watch.hex").read_bytes(), case
    assert read("target.hex") == (first / f"{arm}.hex").read_bytes(), case
    assert len(twelve.linux(log, item["driver"])) == len(values), case
    faults = twelve.FAULTS if arm == "challenge" else {}
    reads, alarms, probe = twelve.measurements(read("pins.csv"), tx, item, faults)
    assert len(reads) == len(values)
    if driver == "ltc2991":
        assert (
            not values and not alarms and [t["tx"] for t in probe] == ["0700", "0600", "0810", "01f8"]
        )
        assert len(tx) == 4 and all(t["n"] == 0 for t in probe)
    else:
        assert len(values) == 7 and read("vote.txt") == b"VOTE 0\n", case
        for i, pair in enumerate(values, 1):
            if i not in faults:
                assert pair == (0, item["m" + twelve.SCHEDULE[i - 1]]), case
        if faults:
            want = {"adm1029": (0, -121000), "emc2103": (0, 20500)}
            assert values[5] == want.get(driver, (121, None)), case
            if driver == "emc2103":
                assert b"reg 0x00, err -121" in log and values[5] == values[4], case
    return len(alarms)


def cases():
    for model in ("rtl", "gates"):
        for driver in sorted(pincheck.PROFILES):
            yield "matrix", model, driver, 121
            if driver in SIX:
                yield "matrix", model, driver, 6
                yield "control", model, driver, 121
                yield "control", model, driver, 6
        for driver in sorted(json.loads((DRAW / "draw.json").read_bytes())["selected"]):
            for arm in ("clean", "challenge"):
                yield "draw", model, driver, arm


def check_adapter():
    index = StringIO()
    writer = csv.writer(index, lineterminator="\n")
    writer.writerow(
        [
            "group",
            "model",
            "driver",
            "test",
            "sample_count",
            "exchanges",
            "alarms",
            "missed_ack_read",
            "errno",
            "value_millidegrees_C",
            "status",
            "directory",
        ]
    )
    results = {}
    calls = total = 0
    with ZipFile(PACK) as z, ZipFile(MATRIX) as first, ZipFile(DRAW / "recordings.zip") as second:
        check_build(z)
        assert sum(s.endswith("/linux-console.log") for s in z.namelist()) == 138
        for group, model, driver, test in cases():
            if group == "draw":
                case = f"draw/{model}/{driver}/{test}/"
                baseline = f"cases/{driver}/{model}-{test}/"
                original = second
                errno = 121
            else:
                case = f"{group}/{model}/{driver}-{test}/"
                study = "stock" if test == 121 else "repeat"
                if group == "control":
                    study = "pair/checked" if driver in ("lm77", "ds1621") else "control/checked"
                baseline = f"linux-evidence/matrix/work/{study}/{model}/{driver}-{test}/"
                original = first
                errno = test

            def read(name):
                return z.read(case + name)

            def prior(name):
                return original.read(baseline + name)

            log = read("linux-console.log")
            assert b"Linux version 7.4.0 " in log and b"Kernel panic" not in log, case
            args = re.search(rb"Kernel command line: .* -- (.+)", log)[1].split()
            assert int(args[3]) == errno and args[-1 if len(args) == 5 else 0].decode() == driver, case
            values = samples(log)
            tx = [json.loads(line) for line in read("exchanges.jsonl").splitlines()]
            key = (group, model, driver, test)
            if driver == "ds620":
                assert not values and not tx and b"MATRIX_GUEST_EXIT 1" in log, case
                assert b"find bound driver: No such file or directory" in log, case
                writer.writerow([*key, 0, 0, 0, "", "", "", "no driver", case])
                continue
            assert values == samples(prior("linux-console.log")), case
            wires = (read("pins.csv"), read("exchanges.jsonl"))
            assert wires == (prior("pins.csv"), prior("exchanges.jsonl")), case
            if group == "draw":
                alarms = check_draw(case, read, log, driver, test, values, tx)
                missed = 6 if values and test == "challenge" else None
            else:
                alarms = check_matrix(
                    case, read, prior, log, driver, errno, values, group == "control"
                )
                missed = 8
            assert [t["phase"] for t in tx if t["rx"] is None] == ([missed] if missed else []), case
            if model == "gates":
                assert results[group, "rtl", driver, test] == (values, wires, alarms), case
            if group == "control":
                stock, pins, _ = results["matrix", model, driver, test]
                assert [i for i, (a, b) in enumerate(zip(stock, values), 1) if a != b] == [8], case
                if driver not in ("ds1621", "lm77"):
                    assert pins == wires, case
            if test == 6:
                assert results[group, model, driver, 121][1] == wires, case
            results[key] = values, wires, alarms
            calls += len(tx)
            total += len(values)
            err, val = values[missed - 1] if missed else (None, None)
            writer.writerow(
                [
                    *key,
                    len(values),
                    len(tx),
                    alarms,
                    missed,
                    err,
                    val,
                    "complete" if values else "no channel",
                    case,
                ]
            )
    assert (len(results), calls, total) == (136, 9752, 1280)
    assert sum(a for (g, m, _, _), (_, _, a) in results.items() if g == "draw" and m == "rtl") == 33
    assert index.getvalue() == (HERE / "adapter/cases.csv").read_text(), "case index"
    print("PASS  Mainline and 7.3.8 agree on 1,280 results and 9,752 exchanges.")
    print("      8 drivers returned temperatures. All 24 local controls returned the intended error.")
    print("      DS620 did not bind. LTC2991 had no requested channel.")


if __name__ == "__main__":
    check_adapter()
    from peripherals.verify import verify

    details = verify()
    assert details["hwmon_reads"] == 40 and details["gpio_callbacks"] == 32342
    assert details["hx711_complete"] == 4 and details["hx711_setup_misses"] == 2
    print("PASS  40 GPIO sensor reads. Four complete HX711 runs and two setup failures.")
