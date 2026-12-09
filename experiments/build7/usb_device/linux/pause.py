# SPDX-License-Identifier: Apache-2.0
"""Run inside the isolated VM container, stopping guest time at each EP0 request."""
import json
import socket
import subprocess
import sys
from time import monotonic, sleep

QMP = "/tmp/guest-monitor"
QEMU = [
    "qemu-system-aarch64", "-machine", "virt", "-cpu", "cortex-a57", "-smp", "1",
    "-m", "256", "-display", "none", "-serial", "stdio", "-monitor", "none",
    "-qmp", f"unix:{QMP},server=on,wait=off", "-no-reboot", "-nic", "none",
    "-kernel", "/out/Image", "-initrd", "/out/initramfs.cpio.gz",
    "-append", "console=ttyAMA0 rdinit=/init panic=1 printk.time=0",
]


def main():
    with subprocess.Popen(QEMU, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                deadline = monotonic() + 8
                while True:
                    try:
                        sock.connect(QMP)
                        break
                    except (FileNotFoundError, ConnectionRefusedError):
                        if monotonic() >= deadline or proc.poll() is not None:
                            raise
                        sleep(0.01)
                monitor = sock.makefile("rwb", buffering=0)
                if "QMP" not in json.loads(monitor.readline()):
                    raise ValueError("missing QMP banner")

                def execute(command):
                    monitor.write(json.dumps(dict(execute=command)).encode() + b"\n")
                    while True:
                        reply = json.loads(monitor.readline())
                        if "event" not in reply:
                            return reply["return"]

                execute("qmp_capabilities")
                for raw in proc.stdout:
                    if raw.startswith(b"URB "):
                        execute("stop")
                        if execute("query-status")["running"]:
                            raise ValueError("guest failed to stop")
                        sys.stdout.buffer.write(raw)
                        sys.stdout.buffer.flush()
                        data = sys.stdin.buffer.readline()
                        if not data:
                            raise EOFError("adapter stopped")
                        proc.stdin.write(data)
                        proc.stdin.flush()
                        execute("cont")
                    else:
                        sys.stdout.buffer.write(raw)
                        sys.stdout.buffer.flush()
                if proc.wait(timeout=5):
                    raise RuntimeError("QEMU exited with an error")
        finally:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    main()
