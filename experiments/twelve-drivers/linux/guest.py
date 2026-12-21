# SPDX-License-Identifier: Apache-2.0
"""Local offline QEMU launch and the only virtual adapter protocol."""
from pathlib import Path
import os
import select
import subprocess

IMAGE = "sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02"
BLACKLIST = "dme1737_init,sm_lm78_init,sensors_w83781d_init"


def launch(work, folder, driver, address, phases, nack, device_type=None):
    suffix = "" if device_type in (None, driver) else f" {device_type}"
    return ["docker", "run", "--rm", "--init", "-i", "--pull", "never",
            "--network", "none", "--platform", "linux/arm64", "--cpus", "1",
            "--memory", "512m", "-v", f"{Path(work).resolve()}:/input:ro",
            "-v", f"{Path(folder).resolve()}:/case", "--entrypoint", "qemu-system-aarch64",
            os.environ.get("MATRIX_IMAGE", IMAGE), "-machine", "virt", "-cpu", "cortex-a57",
            "-smp", "1", "-accel", "tcg,thread=single", "-icount", "shift=2,align=off,sleep=off",
            "-m", "256M", "-display", "none", "-nodefaults", "-serial",
            "file:/case/linux-console.log", "-monitor", "none", "-nic", "none",
            "-kernel", "/input/kernel/Image", "-initrd", "/input/guest.cpio.gz",
            "-append", f"console=ttyAMA0 rdinit=/init panic=1 initcall_blacklist={BLACKLIST} "
                       f"-- {driver} {address} {phases} {nack}{suffix}",
            "-device", "virtio-serial-device", "-chardev", "stdio,id=wire,signal=off",
            "-device", "virtserialport,chardev=wire,name=buscraft.matrix", "-no-reboot"]


def interactive(work, folder, driver, address, phases, nack, exchange, device_type=None):
    with (folder / "qemu.log").open("w") as err:
        qemu = subprocess.Popen(launch(work,folder,driver,address,phases,nack,device_type),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, text=True)
        try:
            seq = 0
            while True:
                if not select.select([qemu.stdout], [], [], 150)[0]:
                    raise TimeoutError(f"{driver} guest hung")
                line = qemu.stdout.readline()
                if not line:
                    break
                tag, i, p, addr, written, length, *data = line.split()
                seq += 1
                if (tag, int(i), int(addr,16), int(written)) != ("BUS",seq,address,len(data)):
                    raise ValueError(line)
                outcome = exchange(seq,int(p),bytes.fromhex("".join(data)),int(length))
                if outcome is not None and len(outcome) != int(length):
                    raise ValueError(f"wrong reply length for {line.strip()}")
                status = int(outcome is None)
                print("R", seq, status, (outcome or b"").hex(" "), file=qemu.stdin, flush=True)
            if qemu.wait(timeout=10):
                raise RuntimeError((folder/"qemu.log").read_text())
        finally:
            if qemu.poll() is None:
                qemu.kill()
                qemu.wait()
    log = (folder/"linux-console.log").read_text()
    if f"MATRIX_DRIVER {driver}\n" not in log or "MATRIX_GUEST_EXIT 0" not in log:
        raise RuntimeError(log[-450:])
    return log
