"""Boot one isolated Linux system and couple each bus request to two running engines."""

import hashlib
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
from chip import livechip as icarus
from fast import livechip as verilator

if not __debug__:
    sys.exit("Run without -O.")
here = Path(__file__).resolve().parent
docker = os.environ.get(
    "DHT_IMAGE", "sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02"
)
test = "320018054f"
valid = "320018004a"
again = "320019004b"
cases = {
    "primary": ("stock", "pair", test, again),
    "valid": ("stock", "pair", valid, again),
    "checksum": ("stock", "pair", "320018054b", again),
    "other": ("stock", "pair", "320018024c", again),
    "expiry": ("stock", "expiry", test, again),
    "primed": ("stock", "primed", valid, test),
    "comparison": ("comparison", "pair", test, again),
}
for value in (17, 31):
    cases["cached" + str(value)] = (
        "stock",
        "primed",
        bytes([50, 0, value, 0, 50 + value]).hex(),
        test,
    )


def qemu(folder, driver, schedule):
    return [
        "docker",
        "run",
        "--rm",
        "--init",
        "-i",
        "--pull",
        "never",
        "--network",
        "none",
        "--name",
        "dht11-" + folder.name,
        "--platform",
        "linux/arm64",
        "--cpus",
        "1",
        "--memory",
        "512m",
        "-v",
        f"{here}/out:/input:ro",
        "-v",
        f"{folder}:/case",
        "-v",
        f"{here}/linux:/study:ro",
        "--entrypoint",
        "/usr/local/bin/python3",
        docker,
        "-B",
        "/study/pace.py",
        "-machine",
        "virt",
        "-cpu",
        "cortex-a57",
        "-smp",
        "1",
        "-accel",
        "tcg,thread=single",
        "-icount",
        "shift=0,align=off,sleep=off",
        "-m",
        "256M",
        "-display",
        "none",
        "-nodefaults",
        "-serial",
        "file:/case/linux.log",
        "-monitor",
        "none",
        "-nic",
        "none",
        "-no-reboot",
        "-kernel",
        "/input/Image",
        "-initrd",
        f"/input/{driver}.gz",
        "-append",
        f"console=ttyAMA0 loglevel=8 rdinit=/init panic=1 -- {schedule}",
        "-device",
        "virtio-serial-device",
        "-chardev",
        "stdio,id=wire,signal=off",
        "-device",
        "virtserialport,chardev=wire,name=buscraft.dht",
    ]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(case, engine="verilator"):
    assert engine in ("verilator", "rtl", "gates")
    full = engine == "verilator"
    model = "rtl" if full else engine
    prefix = "full-" if full else ""
    Chip = (verilator if full else icarus).Chip
    t0 = time.monotonic()
    driver, schedule, a, b = cases[case]
    folder = here / "boot" / (prefix + model + "-" + case)
    folder.mkdir(parents=True)
    pins = folder / "chip"
    pins.mkdir()
    info = dict(
        case=case,
        model=model,
        driver=driver,
        schedule=schedule,
        first=a,
        second=b,
        image=sha(here / "out/Image"),
        initrd=sha(here / "out" / (driver + ".gz")),
        qemu=qemu(folder, driver, schedule),
    )
    (folder / "meta.json").write_text(json.dumps(info, indent=2) + "\n")

    def log(text):
        print(folder.name, round(time.monotonic() - t0, 2), text, flush=True)

    log("loading")
    chip = Chip(pins, bytes.fromhex(a), bytes.fromhex(b), model=model)
    cursor = None
    previous = None
    number = 0
    reads = []
    with (folder / "qemu.log").open("w") as stderr, (folder / "link.jsonl").open("w") as out:

        def record(event, **f):
            print(json.dumps(dict(event=event, **f)), file=out, flush=True)

        def advance(t):
            nonlocal cursor
            if cursor is None:
                return
            delta = t - cursor
            assert delta >= 0, (t, cursor)
            elide = 0
            if not full and delta > 2000000000:
                assert schedule in ("primed", "expiry") and delta > 2100000000
                elide = 2100000000
            if delta > elide:
                chip.idle(delta - elide)
            record("idle", start=cursor, stop=t, elapsed_ns=delta, elided_ns=elide, chip_ns=chip.ns)
            cursor = t

        log("boot")
        guest = subprocess.Popen(
            info["qemu"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, bufsize=0
        )
        try:
            while True:
                if not select.select([guest.stdout], [], [], 45)[0]:
                    raise TimeoutError("no GPIO message")
                line = guest.stdout.readline().decode().strip()
                if not line:
                    raise RuntimeError("guest left")
                tag, *args = line.split()
                if tag == "START":
                    idx, start, low, prev_end = map(int, args)
                    assert idx == number + 1 and prev_end == (previous or 0)
                    assert 18000000 <= low <= 30000000, low
                    advance(start)
                    log(f"host start {idx}, {low} ns")
                    record(
                        "start", seq=idx, start=start, low=low, prev_end=prev_end, chip_ns=chip.ns
                    )
                    response = chip.request(low)
                    assert len(response) == 84 and all(
                        x < y for x, y in zip(response, response[1:])
                    )
                    number = idx
                    record(
                        "response", seq=idx, edges_ns=response, chip_ns=chip.ns, tail=chip.tail_ns
                    )
                    data = ("EDGES %d " % idx + " ".join(map(str, response)) + "\n").encode()
                    assert guest.stdin.write(data) == len(data)
                    log(f"engine response {idx}, {response[0]} to {response[-1]} ns")
                    cursor = None
                elif tag == "READ":
                    (
                        step,
                        begin,
                        end,
                        err,
                        value,
                        starts,
                        releases,
                        driven,
                        count,
                        calls,
                        start,
                        low,
                        zero,
                        last,
                        at,
                        res,
                    ) = args
                    r = {
                        k: int(v)
                        for k, v in zip(
                            "step begin end err value starts releases driven count calls start low zero last at res".split(),
                            args,
                        )
                        if v != "NA"
                    }
                    assert int(step) == len(reads) + 1 and int(starts) == int(releases) == number
                    assert int(driven) == 0 and (int(count), int(calls)) == (84, 83)
                    assert int(last) == int(zero) + response[-1]
                    assert int(begin) < int(end) < int(at)
                    if cursor is None:
                        previous = int(last)
                        cursor = previous + chip.tail_ns
                    assert previous == int(last)
                    record("read", **r)
                    log(f"read {step}: {value} errno {err}, {number} start(s)")
                    reads.append(r)
                    advance(int(at))
                elif tag == "DONE":
                    assert len(reads) == (2 if schedule == "pair" else 3)
                    record("done", starts=number, chip_ns=chip.ns)
                    guest.stdin.write(b"K")
                    break
                else:
                    raise RuntimeError(line)
            assert guest.wait(timeout=30) == 0
        finally:
            if guest.poll() is None:
                subprocess.run(
                    ["docker", "stop", "-t", "1", "dht11-" + folder.name], capture_output=True
                )
                guest.wait(timeout=10)
            chip.close()
    console = (folder / "linux.log").read_text()
    assert "LIVE_EXIT 0" in console and "Power down" in console
    result = dict(
        reads=reads,
        starts=number,
        watcher_starts=chip.starts,
        seconds=round(time.monotonic() - t0, 3),
    )
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    log("complete")


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", choices=cases)
    cli.add_argument(
        "engine", choices=("verilator", "rtl", "gates"), nargs="?", default="verilator"
    )
    args = cli.parse_args()
    run(args.case, args.engine)
