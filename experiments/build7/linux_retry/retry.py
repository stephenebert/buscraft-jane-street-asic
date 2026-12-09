"""Does one immediate retry hit a cached false temperature or read the device?"""
import argparse
import json
from pathlib import Path
import re

from controls.standalone import CASES, WORDS, digest, guest, require, transactions

ROOT = Path("retry")


def boot(variant, driver, code, folder):
    register = b"\xaa" if driver == "ds1621" else b"\x00"
    seen = set()
    traffic = []
    replies = (*WORDS[driver], WORDS[driver][-1])

    def exchange(seq, phase, tx, length):
        rx = "00" * length
        if tx == register and length == 2 and phase not in seen:
            require(1 <= phase <= 7, "unplanned read")
            seen.add(phase)
            rx = replies[phase - 1]
        traffic.append([seq, phase, tx.hex(), length, rx])
        return None if rx is None else bytes.fromhex(rx)

    folder.mkdir()
    guest.interactive(ROOT / variant, folder, driver, 0x48, 7, code, exchange)
    (folder / "adapter.jsonl").write_text("".join(json.dumps(row) + "\n" for row in traffic))


def check(variant, driver, code, folder):
    log = (folder / "linux-console.log").read_text()
    require(not (folder / "qemu.log").read_bytes(), "QEMU stderr")
    require("Linux version 7.3.8 " in log and
            f"Kernel command line: console=ttyAMA0 rdinit=/init panic=1 -- {driver} 72 7 {code}\n" in log,
            "wrong kernel or boot arguments")
    require(not any(s in log for s in ["BUG:", "WARNING:", "Kernel panic", "Oops:"]), "kernel fault")
    lines = [s for s in log.splitlines() if s.startswith("MATRIX_")]
    require(len(lines) == 11 and lines[0] == f"MATRIX_DRIVER {driver}" and
            lines[-2:] == ["MATRIX_GUEST_COMPLETE", "MATRIX_GUEST_EXIT 0"], "guest status")
    retry = re.fullmatch(r"MATRIX_RETRY_START ms=(\d+)", lines.pop(6))
    require(retry, "retry marker")
    started = int(retry.group(1))
    values = []
    previous = 0
    for i, line in enumerate(lines[1:-2], 1):
        m = re.fullmatch(rf"MATRIX_SAMPLE {i} errno=(\d+)(?: value=(-?\d+))? ms=(\d+)", line)
        require(m, line)
        err, temp, ms = m.groups()
        require((int(err) == 0) == (temp is not None), line)
        stamp = int(ms)
        if i == 6:
            delay = started - previous
            require(0 <= delay < 100 and started <= stamp, "guest did not retry immediately")
        else:
            require(stamp - previous >= 8100, "cache interval too short")
        previous = stamp
        values.append(int(temp) if temp is not None else f"E{err}")
    normal = 28000 if driver == "ds1621" else 32000
    baseline = 24000 if driver == "ds1621" else 16000
    failed = 0 if code == 6 else (-438 if driver == "ds1621" else -7500)
    problem = [failed, failed] if variant == "stock" else [f"E{code}", normal]
    require(values == [baseline, 0, -7500, normal, *problem, normal], (folder, values))
    rows = [json.loads(s) for s in (folder / "adapter.jsonl").read_text().splitlines()]
    expected = transactions(driver, variant)
    final = [row[2:] for row in expected if row[1] == 6]
    if variant == "stock":
        expected = [row for row in expected if row[1] != 6]
    for row in final:
        expected.append([len(expected) + 1, 7, *row])
    require(rows == expected, (folder, "unexpected transfer history"))
    count = sum(row[1] == 6 for row in rows)
    print(folder.name, values, "retry transactions", count, "guest issue delay (ms)", delay)
    return {"values": values, "retry_start_delta_ms": delay, "retry_transfers": count,
            "traffic_sha256": digest(folder / "adapter.jsonl"),
            "log_sha256": digest(folder / "linux-console.log")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    report = {"initramfs_sha256": digest(ROOT / "guest.cpio.gz"), "guest_source": digest(ROOT / "guest.c")}
    for variant, driver, code in CASES:
        name = f"{variant}-{driver}-{code}"
        folder = ROOT / name
        require(digest(ROOT / variant / "kernel/Image") == digest(Path(variant, "kernel/Image")), "kernel")
        require(digest(ROOT / variant / "guest.cpio.gz") == report["initramfs_sha256"], "initramfs")
        if args.run:
            boot(variant, driver, code, folder)
        report[name] = check(variant, driver, code, folder)
    output = ROOT / "report.json"
    if not output.exists():
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    else:
        require(json.loads(output.read_text()) == report, "retry report differs")


if __name__ == "__main__":
    main()
