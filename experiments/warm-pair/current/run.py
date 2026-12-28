import os, sys, time, json, shutil, subprocess, hashlib
from pathlib import Path
from contextlib import contextmanager

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))
from sim.run import command
from linux.adapter import scan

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
            else "near" + stem if case == "near" else stem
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
                    ROOT.parent / "bench.sv",
                    ROOT.parent / "sim/build.json",
                    ROOT / "firmware.py",
                    ROOT / "run.py",
                    *work.glob("*.hex"),
                    ROOT / "followup.sha256",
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


CASES = {
    "a": (1, 1),
    "b": (2, 2),
    "both": (3, 3),
    "ab": (1, 3),
    "ba": (2, 3),
    "near": (1, 3),
    "zero": (1, 1),
}
if __name__ == "__main__":
    assert (
        sig(ROOT / "followup.sha256")
        == "720ae90435e931ba844d85f30df5062dece80e1f7c6072800221cba25ee81dd6"
    )
    case = sys.argv[1]
    dst = ROOT / "runs" / case
    with active(dst, "rtl", case) as exchange:
        readings = scan(exchange, dst / "linux", "mainline", *CASES[case])
        writejson(dst / "readings.json", readings)
        print("TEMPERATURE", readings, flush=True)
