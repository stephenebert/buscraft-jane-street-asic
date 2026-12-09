# SPDX-License-Identifier: Apache-2.0
"""Drive an isolated QEMU guest through its serial console, one CAN packet at a time."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import select
import subprocess
from time import monotonic
from uuid import uuid4


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, payload):
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


class Guest:
    """Idle between commands, with timeouts only on actual I/O requests."""

    def __init__(self, build, trace, image=None):
        self.build = Path(build).resolve()
        self.trace = Path(trace).resolve()
        image_id = self.build / "image-id"
        self.image = image or os.environ.get("B7_CAN_IMAGE")
        if not self.image:
            self.image = image_id.read_text().strip() if image_id.exists() else "buscraft-socketcan-local"
        self.buffer = b""
        self.records = []
        self.tx = self.rx = 0
        self.name = "slcan-" + uuid4().hex

    def __enter__(self):
        self.trace.mkdir(parents=True, exist_ok=True)
        for f in ("guest.log", "stream.json", "guest-build.json"):
            require(not (self.trace / f).exists(), "choose a new guest trace path")
        files = ("Image", "initramfs.cpio.gz", "config", "requested.config", "release",
                 "versions", "guest.sha256", "sources.sha256")
        self.identity = {
            "artifacts": {f: digest(self.build / f) for f in files},
            "image": subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{.Id}}", self.image], text=True
            ).strip(),
            "kernel": (self.build / "release").read_text().strip(),
            "tools": (self.build / "versions").read_text().splitlines(),
            "guest": (self.build / "guest.sha256").read_text().splitlines(),
            "sources": (self.build / "sources.sha256").read_text().splitlines(),
        }
        for option in ("CAN", "CAN_RAW", "CAN_SLCAN", "UNIX98_PTYS"):
            require("CONFIG_" + option + "=y" in (self.build / "config").read_text().splitlines(),
                    "missing kernel feature " + option)
        args = ["qemu-system-aarch64", "-machine", "virt", "-cpu", "cortex-a57", "-smp", "2",
                "-m", "256", "-display", "none", "-serial", "stdio", "-monitor", "none",
                "-no-reboot", "-nic", "none", "-kernel", "/out/Image",
                "-initrd", "/out/initramfs.cpio.gz", "-append", "console=ttyAMA0 rdinit=/init panic=1"]
        self.identity["qemu"] = args
        save(self.trace / "guest-build.json", self.identity)
        self.log = (self.trace / "guest.log").open("xb", buffering=0)
        cmd = ["docker", "run", "--rm", "--network", "none", "-i", "--name", self.name,
               "-v", str(self.build) + ":/out:ro", self.identity["image"], *args]
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, bufsize=0)
            boot = []
            while True:
                line = self._line()
                boot.append(line)
                if line == "READY":
                    break
            for item in ("slcan: serial line CAN interface driver", "can: raw protocol",
                         "ATTACHED line=17 dev=slcan0", "MONITOR candump -x can0,555:C00007FF",
                         "COUNTS tx=0 rx=0 dropped=0 errors=0"):
                require(item in boot, "missing startup record " + item)
            require(any("can0: <NOARP,UP,LOWER_UP>" in t for t in boot), "can0 did not come up")
            return self
        except BaseException:
            self._close()
            raise

    def _line(self):
        end = monotonic() + 30
        while b"\n" not in self.buffer:
            fd = self.proc.stdout.fileno()
            if not select.select([fd], [], [], max(0, end - monotonic()))[0]:
                raise TimeoutError("guest stopped responding, see guest.log")
            chunk = os.read(fd, 65536)
            require(chunk, "unexpected guest EOF, see guest.log")
            self.log.write(chunk)
            self.buffer += chunk
        raw, self.buffer = self.buffer.split(b"\n", 1)
        line = raw.rstrip(b"\r").decode("ascii")
        require(not line.startswith(("FAIL ", "Kernel panic")), line)
        return line

    def _command(self, cmd):
        payload = (cmd + "\n").encode("ascii")
        require(self.proc.stdin.write(payload) == len(payload), "short command")

    def send(self, identifier, data):
        """Run cansend, then return the eight bytes from the SLCAN driver's PTY."""
        require(0 <= identifier < 0x800 and identifier != 0x555 and 0 <= data < 256,
                "expected a non-node standard identifier and one byte")
        frame = f"{identifier:03X}#{data:02X}"
        self._command("T " + frame)
        serial = self._line()
        match = re.fullmatch(r"SERIAL (t[0-7][0-9A-F]{2}1[0-9A-F]{2}) CR", serial)
        require(match, "invalid SLCAN output " + serial)
        raw = match[1] + "\r"
        require(raw == f"t{identifier:03X}1{data:02X}\r", "cansend and slcan disagree")
        self.records.append({"event": "tx", "cansend": frame, "serial": raw})
        self.tx += 1
        return raw.encode("ascii")

    def receive(self, raw):
        """Write one node frame to the driver, then collect the actual candump line."""
        require(re.fullmatch(rb"t5551[0-9A-F]{2}\r", raw), "expected node ID 555, DLC 1")
        text = raw.decode("ascii")
        self._command("R " + text[:-1])
        line = self._line()
        require(line.split() == ["CANDUMP", "can0", "RX", "-", "-", "555", "[1]", text[5:7]],
                "unexpected candump output " + line)
        self.rx += 1
        self.records.append({"event": "rx", "serial": text, "candump": line[len("CANDUMP "):]})
        return line[len("CANDUMP "):]

    def _count(self, finish):
        self._command("END" if finish else "Q")
        line = self._line()
        require(line == f"COUNTS tx={self.tx} rx={self.rx} dropped=0 errors=0", line)
        require(self._line() == ("DONE" if finish else "QUIET"), "pending frame")
        self.records.append({"event": "end" if finish else "quiet", "tx": self.tx, "rx": self.rx})

    def quiet(self):
        """Check for a queued candump line, remaining PTY bytes, or a counter mismatch."""
        self._count(False)

    def _close(self):
        if hasattr(self, "proc"):
            if self.proc.poll() is None:
                subprocess.run(["docker", "stop", "-t", "1", self.name],
                               capture_output=True, timeout=15, check=False)
                self.proc.wait(timeout=15)
            self.proc.stdout.close()
            self.proc.stdin.close()
        self.log.close()

    def __exit__(self, typ, value, traceback):
        try:
            if typ is None:
                self._count(True)
                require(self._line() == "EXIT 0", "guest application failure")
                require(self._line() == "reboot: Power down", "unclean poweroff")
                require(self.proc.wait(timeout=15) == 0, "QEMU failure")
                save(self.trace / "stream.json", self.records)
        finally:
            self._close()
