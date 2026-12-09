#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Live Linux HX711 direct reads over a dedicated QEMU UART to public Buscraft pins."""
import argparse
from contextlib import ExitStack
import csv
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.hx711_timing.firmware import channel_target, write_hex
from experiments.linux_integration.prepare_guest import make_initramfs, rootfs

RTL = ["src/flex_core.v", "src/flex_loader.v", "src/flex_top.v"]
BASELINE = ROOT / "hardware/build3"
CLOCK_NS = 25
HALF_CLOCKS = 100
DEFAULT = {"a128": 0x123456, "b32": 0xe1c387, "a64": 0x5321c7}
DRIVER_SHA = "8fd15972462ff6104152d39f0d6b1581061e904fc3d72059f655f20ca0a083f6"


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def routed_sources(attempt, models):
    """Bind the Linux experiment to the same netlist as the qualified reader."""
    audit = json.loads((attempt / "audit.json").read_text())
    reader = json.loads((ROOT / "experiments/prepared_bit/identified-output-repair.json").read_text())
    netlist = attempt / "run/final/nl/tt_um_stephen_ebert_flex.nl.v"
    digest = sha(netlist)
    if (audit["status"] != "passed" or not audit.get("sensor_output_repair")
            or audit["hardware_identity"] != reader["gate_identity"]
            or digest != audit["exports_sha256"]["netlist"] or digest != reader["exports_sha256"]["netlist"]):
        raise ValueError("Layout differs from the qualified build-4 sensor output repair")
    sources = {}
    for name, expected in {
        "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
        "sg13cmos5l_stdcell.v": "485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735",
    }.items():
        path = models / name
        if sha(path) != expected:
            raise ValueError("Incorrect PDK simulation model: " + name)
        sources[name] = path
    sources[netlist.name] = netlist
    return sources


def qmp_command(monitor, name):
    monitor.write(json.dumps({"execute": name}).encode() + b"\n")
    while True:
        response = json.loads(monitor.readline())
        if "return" in response:
            return response["return"]
        if "event" not in response:
            raise RuntimeError(f"QEMU {name}: {response}")


def prepare(kernel, out):
    mod = out / "module"
    mod.mkdir()
    shutil.copy2(HERE / "gpio_bridge.c", mod)
    (mod / "Kbuild").write_text("obj-m += gpio_bridge.o\n")
    with (out / "module.log").open("w") as log:
        subprocess.run(["make", "-C", "/kernel-build", "ARCH=arm64", f"M={mod}", "modules"],
                       check=True, stdout=log, stderr=subprocess.STDOUT)
    fs = out / "rootfs"
    rootfs(fs)
    shutil.copy2(mod / "gpio_bridge.ko", fs)
    shutil.copy2(HERE / "guest_init.sh", fs / "init")
    (fs / "init").chmod(0o755)
    make_initramfs(fs, out / "initrd.cpio.gz")
    common = ["qemu-system-aarch64", "-machine", "virt", "-cpu", "cortex-a57",
              "-m", "256", "-smp", "2", "-display", "none", "-monitor", "none",
              "-nic", "none", "-no-reboot", "-kernel", str(kernel / "Image"),
              "-initrd", str(out / "initrd.cpio.gz"), "-append", "console=hvc0 rdinit=/init panic=1"]
    # Hide the transport UART from the Linux AMBA console driver, while the QEMU
    # hardware remains installed at 0x09000000 for the GPIO fixture's atomic RPC.
    subprocess.run(common + ["-machine", f"dumpdtb={out}/virt.dtb"], check=True)
    subprocess.run(["fdtput", "-t", "s", str(out / "virt.dtb"), "/pl011@9000000", "status", "disabled"], check=True)
    return common + ["-dtb", str(out / "virt.dtb")]


def run(args):
    kernel, out = args.kernel.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if sha(kernel / "hx711.upstream.c") != DRIVER_SHA:
        raise ValueError("Linux driver source mismatch")
    sources = routed_sources(args.layout, args.models) if args.layout else {f: BASELINE / f for f in RTL}
    qcmd = prepare(kernel, out)
    samples = dict(DEFAULT)
    if args.profile == "swapped":
        samples["a128"], samples["b32"] = samples["b32"], samples["a128"]
    if args.profile == "stale":
        samples["b32"] = samples["a128"]
    image = channel_target(**samples, fast=args.fast, prepared=args.prepared)
    write_hex(out / "firmware.hex", image)
    cad = Path("/opt/oss-cad-suite/bin")
    binary = out / "pin_bridge.vvp"
    if args.prepared and not args.layout:
        from experiments.prepared_bit.candidate import materialize
        sources["src/flex_core.v"] = materialize(out / "candidate_core.v")
    with (out / "compile.log").open("w") as log:
        subprocess.run([str(cad / "iverilog"), "-g2012", "-s", "hx711_pin_bridge", "-o", str(binary),
                        *(str(source) for source in sources.values()), str(HERE / "pin_bridge.v")],
                       check=True, stdout=log, stderr=subprocess.STDOUT)
    simcmd = [str(cad / "vvp"), str(binary), f"+IMAGE={out}/firmware.hex",
              f"+WORDS={len(image)}", f"+TRACE={out}/pins.csv"]
    with (out / "sim.log").open("w") as errors, (out / "gpio.csv").open("w", newline="") as events, \
         tempfile.TemporaryDirectory(prefix="hx-qemu-") as td, ExitStack() as devices:
        server = devices.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        endpoint = str(Path(td) / "pins.sock")
        server.bind(endpoint)
        server.listen()
        server.settimeout(30)
        qcmd += ["-chardev", f"socket,id=pins,path={endpoint}", "-serial", "chardev:pins",
                 "-device", "virtio-serial-device", "-chardev", f"file,id=console,path={out}/console.log",
                 "-device", "virtconsole,chardev=console"]
        if args.layout:
            qmp_path = str(Path(td) / "control.sock")
            qmp_listener = devices.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            qmp_listener.bind(qmp_path)
            qmp_listener.listen(1)
            qmp_listener.settimeout(30)
            qcmd += ["-qmp", f"unix:{qmp_path},server=off"]
            pause_writer = csv.writer(devices.enter_context((out / "pauses.csv").open("w", newline="")))
            pause_writer.writerow(["seq", "cycles", "gate_end_time_ps", "host_wait_seconds"])
        manifest = dict(profile=args.profile, prepared=args.prepared, clock_ns=CLOCK_NS, half_cycles=HALF_CLOCKS,
                        poll_cycles=(2000 if args.fast else 400000), fast_conversion=args.fast,
                        firmware_inputs=samples, firmware_words=len(image), qemu=qcmd,
                        simulator=simcmd, hashes={f: sha(source) for f, source in sources.items()},
                        baseline_hashes={f: sha(BASELINE / f) for f in RTL},
                        image_sha256=sha(kernel / "Image"), driver_sha256=DRIVER_SHA,
                        fixture_sha256=sha(out / "module/gpio_bridge.ko"), firmware_sha256=sha(out / "firmware.hex"))
        if args.layout:
            manifest["implementation"] = "routed build 4, functional cells, no SDF"
            manifest["layout_audit_sha256"] = sha(args.layout / "audit.json")
            manifest["vm_paused_during_conversion_poll"] = True
        save(out / "run.json", manifest)
        writer = csv.writer(events)
        writer.writerow(["seq", "request", "cycles", "time_ps", "sck", "dout", "reply"])
        sim = subprocess.Popen(simcmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=errors, text=True, bufsize=1)
        vm = None
        try:
            startup = sim.stdout.readline().strip()
            if startup != "READY":
                raise RuntimeError(f"RTL startup: {startup}")
            with (out / "qemu.log").open("w") as log:
                vm = subprocess.Popen(qcmd, stdout=log, stderr=subprocess.STDOUT)
                conn, _ = server.accept()
                with conn, ExitStack() as stack:
                    if args.layout:
                        control = stack.enter_context(qmp_listener.accept()[0])
                        control.settimeout(30)
                        monitor = stack.enter_context(control.makefile("rwb", buffering=0))
                        if "QMP" not in json.loads(monitor.readline()):
                            raise RuntimeError("QEMU monitor handshake failed")
                        qmp_command(monitor, "qmp_capabilities")
                    conn.settimeout(45)
                    previous = None
                    after_fall, previous_busy_poll = False, False
                    seq = 0
                    while True:
                        request = conn.recv(1).decode("ascii")
                        if not request:
                            break
                        if request not in ("H", "L", "G", "a", "b"):
                            raise RuntimeError("unexpected PL011 data " + repr(request))
                        delay = HALF_CLOCKS if request in ("H", "L") else 0
                        is_poll = request == "G" and not after_fall
                        if is_poll and previous_busy_poll:
                            delay = manifest["poll_cycles"]
                        op = {"H": 1, "L": 2}.get(request, 0)
                        # A 10 ms modeled wait can take minutes in four-state gate simulation.
                        # Freeze guest time during that interval so RCU does not count simulator
                        # wall time spent waiting inside the GPIO transport as a stuck guest CPU.
                        pause_guest = args.layout and delay == manifest["poll_cycles"]
                        if pause_guest:
                            wait_start = time.monotonic()
                            qmp_command(monitor, "stop")
                            if qmp_command(monitor, "query-status")["running"]:
                                raise RuntimeError("QEMU remained active during conversion poll")
                        print(op, delay, file=sim.stdin, flush=True)
                        fields = sim.stdout.readline().split()
                        if len(fields) != 4 or fields[0] != "PIN":
                            raise RuntimeError(f"invalid pin data: {fields}")
                        _, gate_time, sck, dout = fields
                        reply = dout if request == "G" else "K"
                        seq += 1
                        writer.writerow([seq, request, delay, gate_time, sck, dout, reply])
                        events.flush()
                        conn.sendall(reply.encode("ascii"))
                        if pause_guest:
                            qmp_command(monitor, "cont")
                            if not qmp_command(monitor, "query-status")["running"]:
                                raise RuntimeError("QEMU did not resume after conversion poll")
                            pause_writer.writerow([seq, delay, gate_time, round(time.monotonic() - wait_start, 3)])
                        if request in ("H", "L", "G"):
                            after_fall = request == "L" and previous == "H"
                            previous_busy_poll = is_poll and dout == "1"
                            previous = request
                if vm.wait(timeout=20) != 0:
                    raise RuntimeError("QEMU failed")
            print(9, 0, file=sim.stdin, flush=True)
            if sim.wait(timeout=10):
                raise RuntimeError("simulator failed")
        finally:
            for proc in (sim, vm):
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait()
    from experiments.hx711_linux.audit import audit
    result = audit(out)
    save(out / "audit.json", result)
    if not result["execution_pass"]:
        raise RuntimeError("evidence audit failed: " + str(out / "audit.json"))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kernel", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--profile", choices=["nominal", "swapped", "stale"], default="nominal")
    p.add_argument("--fast", action="store_true", help="short-conversion development run")
    p.add_argument("--prepared", action="store_true", help="use isolated prepared-output core and matching firmware")
    p.add_argument("--layout", type=Path, help="qualified 8x4 layout directory with audit.json and run/final")
    p.add_argument("--models", type=Path, help="qualified CMOS5L standard-cell Verilog model directory")
    args = p.parse_args()
    if bool(args.layout) != bool(args.models) or (args.layout and (not args.prepared or args.fast)):
        p.error("--layout and --models require --prepared and full conversion timing")
    run(args)
