# SPDX-License-Identifier: Apache-2.0
"""Time the submitted EP0 adapter with saved requests, or a local isolated QEMU."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns, sleep
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REV = "0412b554cc6623ad2832fab81d58c5fe47fa11fe"


def frozen(work):
    paths = [
        "tools",
        "src",
        "experiments/build7/blind",
        "experiments/build7/usb_device",
        "experiments/build7/census",
        "experiments/build6/bench",
        "experiments/build7/qualification-inputs.sha256",
        "experiments/build7/physical",
        "experiments/hx711_timing/loader_tasks.vh",
        "librelane_plugin_build7.py",
        "docs/info.md",
        "experiments/build7/collect_qualification.py",
        "librelane_plugin_sram_pdn.py",
        "odb_stripes.py",
        "info.yaml",
    ]
    blob = subprocess.check_output(
        ["git", "archive", "--format=zip", REV, *paths], cwd=ROOT
    )
    source = work / "source"
    with ZipFile(BytesIO(blob)) as z:
        z.extractall(source)
    sys.path.insert(0, str(source))
    from experiments.build7.usb_device import host, linux, audit
    from experiments.build7.usb_device.linux import check

    assert host.__file__ == str(source / "experiments/build7/usb_device/host.py")
    return host, linux, audit, check


def timed_session(linux, lines, pipe, host, events, extra_ms=0):
    def submissions():
        for line in lines:
            if line.startswith("URB "):
                _, seq, setup = line.split()
                events.append(
                    dict(
                        urb=int(seq),
                        setup=setup,
                        start_ps=host.bus.now,
                        start_ns=monotonic_ns(),
                    )
                )
            yield line

    class Replies:
        def write(self, data):
            if extra_ms and len(events) == 1:
                sleep(extra_ms / 1000)
            pipe.write(data)

        def flush(self):
            pipe.flush()
            end = monotonic_ns()
            event = events[-1]
            event["wall_ns"] = end - event.pop("start_ns")
            event["sim_ps"] = host.bus.now - event["start_ps"]

    return linux._session(submissions(), Replies(), host.transfer)


def live_session(guest, metadata, out, linux, host, events, args):
    for name in ("Image", "initramfs.cpio.gz"):
        assert (
            sha256((guest / name).read_bytes()).hexdigest()
            == metadata["artifacts"][name]
        )
    image = "sha256:9c1b5f1b68600b668b88b0ed9e2400a76d72ed6bee65301a1435fc84d48450de"
    assert metadata["image"] == image
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--pull=never",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=1m",
        "-i",
        "-v",
        f"{guest / 'Image'}:/out/Image:ro",
        "-v",
        f"{guest / 'initramfs.cpio.gz'}:/out/initramfs.cpio.gz:ro",
    ]
    if args.paused:
        pause = linux.HERE / "pause.py"
        assert sha256(pause.read_bytes()).hexdigest() == metadata["bridge"]["pause.py"]
        cmd += ["-v", f"{pause}:/pause.py:ro", image, "python3", "-B", "/pause.py"]
    else:
        cmd += [
            image,
            "qemu-system-aarch64",
            "-machine",
            "virt",
            "-cpu",
            "cortex-a57",
            "-smp",
            "1",
            "-m",
            "256",
            "-display",
            "none",
            "-serial",
            "stdio",
            "-monitor",
            "none",
            "-no-reboot",
            "-nic",
            "none",
            "-kernel",
            "/out/Image",
            "-initrd",
            "/out/initramfs.cpio.gz",
            "-append",
            "console=ttyAMA0 rdinit=/init panic=1 printk.time=0",
        ]
        if args.descriptor_ms:
            cmd[-1] += f" usbcore.initial_descriptor_timeout={args.descriptor_ms}"
    with (
        (out / "guest.log").open("xb", buffering=0) as log,
        subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        ) as proc,
    ):
        try:
            records = timed_session(
                linux,
                linux._read(proc.stdout, log),
                proc.stdin,
                host,
                events,
                args.extra_ms,
            )
            assert proc.wait(timeout=10) == 0
            return records
        finally:
            if proc.poll() is None:
                proc.kill()


def main():
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--physical", required=True, type=Path)
    parser.add_argument("--model", choices=("rtl", "gates"), default="rtl")
    parser.add_argument(
        "--guest", type=Path, help="Launch QEMU with this guest instead of replaying"
    )
    parser.add_argument("--paused", action="store_true")
    parser.add_argument(
        "--extra-ms",
        type=int,
        default=0,
        help="Delay the first USB/IP reply in wall time",
    )
    parser.add_argument(
        "--descriptor-ms",
        type=int,
        help="Set the Linux initial device descriptor timeout",
    )
    args = parser.parse_args()
    if args.descriptor_ms is not None and (
        not args.guest or args.paused or not 1 <= args.descriptor_ms <= 30000
    ):
        parser.error("Use a descriptor timeout of 1 to 30000 ms on a running guest")
    if (args.paused or args.extra_ms) and not args.guest:
        parser.error("Pause and delay controls require the live guest")
    assert 0 <= args.extra_ms <= 10_000
    out = args.out.resolve()
    out.mkdir(parents=True)
    os.environ["TMPDIR"] = str(out)
    os.environ["B7_PHYSICAL"] = str(args.physical.resolve())
    host, linux, audit, check = frozen(out)
    from experiments.build7.blind import run

    assert sha256(args.physical.read_bytes()).hexdigest() == run.FREEZE["physical_zip"]
    with ZipFile(ROOT / "results/build7/usb_device/captures.zip") as z:
        prefix = f"guest-{args.model}/"
        saved = z.read(prefix + "guest/guest.log").decode("ascii").splitlines()
        metadata = json.loads(z.read(prefix + "guest/guest-build.json"))
        expected = json.loads(z.read(prefix + "guest/stream.json"))
        pins = z.read(prefix + "pins.csv")
        images = [z.read(f"{n}.hex") for n in range(4)]
    # Replay only submissions. No completion, payload, or inspection text reaches the adapter.
    requests = [line for line in saved if line.startswith(("MON S ", "URB "))]
    events = []
    chip = host.Host(out / "sim", args.model)
    try:
        for i, image in enumerate(images):
            assert (out / "sim" / f"{i}.hex").read_bytes() == image
        if args.guest:
            records = live_session(
                args.guest.resolve(), metadata, out, linux, chip, events, args
            )
        else:
            stream = BytesIO()
            records = timed_session(linux, requests, stream, chip, events)
            assert stream.getvalue().decode().splitlines() == [
                "OK " + r["reply"] for r in expected if r["source"] == "usbip"
            ]
    finally:
        (out / "timing.json").write_text(json.dumps(events, indent=2) + "\n")
        chip.close()
    (out / "stream.json").write_text(json.dumps(records, indent=2) + "\n")
    if args.guest:
        check.check(out)
    assert records == expected and len(events) == 5
    capture = out / "sim/pins.csv"
    assert capture.read_bytes() == pins
    packets = audit.audit(capture)
    assert len(packets) == 69 and sum(p["sender"] == "device" for p in packets) == 23
    assert all(p["valid"] and p.get("turnaround_ok", True) for p in packets)
    result = dict(
        model=args.model,
        source=REV,
        mode=("paused" if args.paused else "unpaused")
        if args.guest
        else "saved requests",
        extra_ms=args.extra_ms,
        descriptor_ms=args.descriptor_ms,
        pins_sha256=sha256(pins).hexdigest(),
        requests=events,
    )
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(
        result["mode"],
        args.model,
        "wall ms",
        [round(e["wall_ns"] / 1e6, 2) for e in events],
    )


if __name__ == "__main__":
    main()
