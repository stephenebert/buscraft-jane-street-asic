import os, sys, time, json, shutil, subprocess, hashlib
from pathlib import Path
from contextlib import contextmanager
from sim.run import command

ROOT = Path(__file__).resolve().parent


def sig(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def writejson(p, obj):
    p.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


@contextmanager
def active(work, model, case):
    work.mkdir(mode=0o700, parents=True)
    s0 = time.monotonic()

    def report(s):
        print(work.name, round(time.monotonic() - s0, 2), s, flush=True)

    extra = []
    for stem in ("left", "right"):
        name = (
            "zero"
            if case == "zero" and stem == "left"
            else "near" if case == "near" and stem == "right" else stem
        )
        src = ROOT / "images" / (name + ".hex")
        shutil.copyfile(src, work / (stem + ".hex"))
        extra.append("+" + stem.upper() + "=" + str(len(src.read_text().splitlines())))
    writejson(
        work / "inputs.json",
        dict(
            model=model,
            case=case,
            utc=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            files={
                p.name: sig(p)
                for p in [
                    ROOT / "bench.sv",
                    ROOT / "sim/build.json",
                    ROOT / "firmware.py",
                    ROOT / "trial.py",
                    *work.glob("*.hex"),
                    ROOT / "FREEZE.sha256",
                ]
            },
        ),
    )
    with command(model) as args, (work / "sim.log").open("w") as log, (
        work / "requests.txt"
    ).open("w") as req:
        c = subprocess.Popen(
            args + extra,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
            text=True,
            cwd=work,
        )
        seq = 0
        warnings = 0
        heard = 0

        def read():
            nonlocal warnings, heard
            for line in c.stdout:
                log.write(line)
                if line.startswith("SDF WARNING:") and line.strip().endswith(
                    "TIMINGCHECK not supported."
                ):
                    warnings += 1
                    continue
                log.flush()
                if line.startswith("HEARD "):
                    heard = int(line.split()[1])
                    report(line.strip())
                    continue
                if line.startswith(("SLOT ", "READY", "COMPLETE")):
                    return line.strip()
                if "FATAL" in line or "ERROR" in line:
                    raise RuntimeError(line)
            raise RuntimeError("Exit %s" % c.wait())

        def exchange(op, mask, alt=0):
            nonlocal seq
            seq += 1
            mode = {"R": 2, "1": 1, "0": 0}[op]
            msg = f"{seq} {mode} {mask} {alt}"
            print(msg, file=req, flush=True)
            print(msg, file=c.stdin, flush=True)
            reply = read().split()
            assert (
                reply[0] == "SLOT" and reply[1:5] == msg.split() and reply[5] in ("0", "1")
            ), reply
            if seq % 10 == 0:
                report("slot " + str(seq))
            return int(reply[5])

        try:
            assert read() == "READY"
            assert warnings == (0 if model == "rtl" else 3044), warnings
            report("ready")
            yield exchange
            print("0 0 0 0", file=c.stdin, flush=True)
            assert read() == "COMPLETE"
            log.write(c.stdout.read())
            assert c.wait() == 0
            guard = next(
                (
                    Path(a.split("=", 1)[1]).read_text().strip()
                    for a in args
                    if a.startswith("+WIRE_PROOF=")
                ),
                None,
            )
        finally:
            if c.poll() is None:
                c.kill()
                c.wait()
    writejson(
        work / "complete.json",
        dict(
            slots=seq,
            seconds=round(time.monotonic() - s0, 3),
            wire_ps=guard,
            warnings=warnings,
            files={p.name: sig(p) for p in work.iterdir() if p.is_file()},
        ),
    )
    report("complete")


def control(exchange, case):
    mask = {"single_a": 1, "single_b": 2, "near": 3, "pair": 3, "zero": 1}[case]

    def bit(o):
        return exchange(str(o), mask)

    def put(x):
        for j in range(8):
            bit((x >> j) & 1)

    def get():
        return sum(bit(1) << j for j in range(8))

    def cmd(x):
        assert bit("R") == 0
        put(0xCC)
        put(x)

    cmd(0x44)
    cmd(0xBE)
    reply = bytes(get() for _ in range(9))
    print("SCRATCHPAD", reply.hex(" "), flush=True)
    if case in ("pair", "zero"):
        assert bit("R") == 0
        put(0xEC)
        print("ALARM first pair", bit(1), bit(1), flush=True)


def run(tag, case, model):
    assert (
        sig(ROOT / "FREEZE.sha256")
        == "268eb7d7bfbc90f67e5f51b0ad3ac6ab9f976594f003032a7dbaf3f0d8cef27a"
    )
    subprocess.run(["shasum", "-a", "256", "-c", "FREEZE.sha256"], check=True, cwd=ROOT)
    work = ROOT / "runs" / tag
    assert not work.exists()
    if model == "rtl":
        with active(work, model, case) as exchange:
            if case in ("old", "new"):
                from linux.adapter import scan

                print("LINUX", case, scan(exchange, work / "linux", case), flush=True)
            else:
                control(exchange, case)
    else:
        src = ROOT / "runs" / case
        h = json.loads((src / "complete.json").read_text())["files"]
        req = src / "requests.txt"
        assert sig(req) == h[req.name]
        with active(work, model, case) as exchange:
            for stem in ["left.hex", "right.hex"]:
                assert sig(work / stem) == h[stem]
            for row in req.read_text().splitlines():
                seq, mode, m, t = map(int, row.split())
                exchange("01R"[mode], m, t)
        assert sig(work / "requests.txt") == sig(req)
        writejson(work / "replayed.json", dict(source=case, requests=sig(req)))


if __name__ == "__main__":
    run(*sys.argv[1:])
