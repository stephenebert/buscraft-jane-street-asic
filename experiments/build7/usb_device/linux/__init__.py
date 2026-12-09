# SPDX-License-Identifier: Apache-2.0
"""Linux EP0 requests in, answers supplied by a pin-level controller callback."""
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
from time import monotonic
from uuid import uuid4

HERE = Path(__file__).resolve().parent


def require(condition, label):
    if not condition:
        raise ValueError(label)


def _read(stream, log):
    buffer = b""
    while True:
        deadline = monotonic() + 45
        while b"\n" not in buffer:
            timeout = max(0, deadline - monotonic())
            if not select.select([stream], [], [], timeout)[0]:
                raise TimeoutError("QEMU stopped responding")
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                require(not buffer, "partial guest line")
                return
            log.write(chunk)
            buffer += chunk
        raw, buffer = buffer.split(b"\n", 1)
        yield raw.rstrip(b"\r").decode("ascii")


def _session(lines, pipe, callback):
    records = []
    address = None
    current = None

    def exchange(source, setup):
        data = callback(setup)
        require(data is None or isinstance(data, bytes), "expected bytes or a STALL")
        if data is not None:
            require(len(data) <= int.from_bytes(setup[6:], "little"), "oversize reply")
        records.append(dict(source=source, setup=setup.hex(),
                            reply=None if data is None else data.hex()))
        return data

    for line in lines:
        require(not line.startswith(("FAIL ", "Kernel panic")), line)
        if line.startswith("MON S "):
            _, _, status, request = line.split()
            current = bytes.fromhex(request)
            require(status == "-115" and len(current) == 8, "usbmon submission")
            if current[:2] == b"\x00\x05":
                require(address is None, "two address changes in one batch")
                address = current
        elif line.startswith("URB "):
            _, _, request = line.split()
            setup = bytes.fromhex(request)
            require(current == setup, "usbmon vs USB/IP")
            # VHCI handles SET_ADDRESS locally. Mirror the original eight bytes
            # before presenting the next request. QMP has stopped the guest.
            if address is not None:
                require(exchange("usbmon", address) == b"", "address status")
                address = None
            answer = exchange("usbip", setup)
            payload = ("STALL" if answer is None else "OK " + answer.hex()) + "\n"
            pipe.write(payload.encode("ascii"))
            pipe.flush()
    require(address is None, "SET_ADDRESS was never mirrored")
    return records


def run(callback, out_path, build=None):
    """Call callback(setup_bytes) for each control. Return bytes or None on stall."""
    build = Path(build or os.environ["B7_USB_GUEST"]).resolve()
    root = Path(out_path).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for name in ("guest.log", "stream.json", "guest-build.json"):
        require(not (root / name).exists(), "choose an empty guest output directory")
    image = (build / "image-id").read_text().strip()
    names = ("Image", "initramfs.cpio.gz", "config", "requested.config", "release",
             "versions", "guest.sha256", "sources.sha256")
    metadata = {
        "image": image,
        "artifacts": {name: sha256((build / name).read_bytes()).hexdigest() for name in names},
        "kernel": (build / "release").read_text().strip(),
        "versions": (build / "versions").read_text().splitlines(),
        "guest": (build / "guest.sha256").read_text().splitlines(),
        "sources": (build / "sources.sha256").read_text().splitlines(),
        "bridge": {name: sha256((HERE / name).read_bytes()).hexdigest()
                   for name in ("pause.py", "__init__.py", "relay.c", "init", "inspect",
                                "kernel.sh", "rootfs.sh")},
    }
    for opt in ("USB", "USBIP_CORE", "USBIP_VHCI_HCD", "USB_MON"):
        require(f"CONFIG_{opt}=y" in (build / "config").read_text().splitlines(), opt)
    (root / "guest-build.json").write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n")
    container = "usb-guest-" + uuid4().hex
    cmd = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "-i",
           "--name", container, "-v", f"{build}:/out:ro", "-v", f"{HERE}:/guest:ro",
           image, "python3", "-B", "/guest/pause.py"]
    with (root / "guest.log").open("xb", buffering=0) as log, subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0
    ) as proc:
        try:
            records = _session(_read(proc.stdout, log), proc.stdin, callback)
            require(proc.wait(timeout=10) == 0, "guest process exit")
        finally:
            if proc.poll() is None:
                subprocess.run(["docker", "kill", container], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15, check=False)
                if proc.poll() is None:
                    proc.kill()
    (root / "stream.json").write_text(json.dumps(records, indent=2) + "\n")
    from .check import check
    check(root)
    return records
