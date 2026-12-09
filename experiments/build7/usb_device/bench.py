# SPDX-License-Identifier: Apache-2.0
"""Talk to Icarus exclusively through the public device pins and loader."""

import os
from pathlib import Path
import subprocess

from ..blind import run as rig
from . import sampler, wire

HERE = Path(__file__).resolve().parent
ROUTES = [0xBA10, 0x3210, 0xDE10, 0x5C98]


def prepare(folder, model, images):
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    rig.check_inputs()
    archive = Path(os.environ["B7_PHYSICAL"])
    rig.extract_models(archive, folder, model != "rtl")
    commands = [f"n={len(images)};"]
    for i, words in enumerate(images):
        (folder / f"{i}.hex").write_text("".join(f"{w:04x}\n" for w in words))
        commands += [
            f"loader_frame(0,3,{14 + i // 2});",
            f"configure({i},16'h{ROUTES[i]:04x});",
            f"upload({i},{len(words)});",
        ]
    for i in reversed(range(len(images))):
        commands += [f"loader_frame(0,3,{14 + i // 2});", f"command({i},3,1);"]
    (folder / "setup.vh").write_text("\n".join(commands) + "\n")
    inputs = [folder / n for n in rig.RAM]
    flags = ["-DFUNCTIONAL"]
    if model == "rtl":
        inputs += [rig.ROOT / "src" / n for n in rig.RTL]
    elif model == "gates":
        inputs += [folder / n for n in (*rig.CELLS, rig.NET)]
    elif model == "slow":
        from ..census.views import extract

        views = folder / "views"
        extract(views)
        inputs = [
            inputs[0],
            views / "sram.v",
            *(folder / n for n in rig.CELLS),
            views / "gates.v",
        ]
        flags = ["-gspecify", "-ginterconnect", "-Tmax"]
    else:
        raise ValueError(model)
    with (folder / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *flags,
                "-I",
                rig.LOADER.parent,
                "-I",
                rig.ROOT / "src",
                "-s",
                "usb_tb",
                "-o",
                "bus.vvp",
                *inputs,
                HERE / "usb_tb.sv",
            ],
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


class Bus:
    def __init__(self, folder, model, images):
        rig.require(__debug__, "protocol checks require Python without -O")
        self.folder = folder.resolve()
        prepare(self.folder, model, images)
        cmd = ["vvp", "bus.vvp"]
        if model == "slow":
            cmd.append("+SDF=" + str(next((self.folder / "views").glob("*slow*.sdf"))))
        self.log = (self.folder / "sim.log").open("w")
        self.p = subprocess.Popen(
            cmd,
            cwd=self.folder,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.now = self.ready()
        self.f = (self.folder / "pins.csv").open()
        assert self.f.readline().strip() == "ps,active,peer,pads,oe"
        self.f.readlines()

    def ready(self):
        for line in self.p.stdout:
            self.log.write(line)
            if line.startswith("READY "):
                self.log.flush()
                return int(line.split()[1])
        raise ValueError("simulator stopped: " + str(self.folder))

    def send(self, packet, gap=2000000, window=8000000, levels=None):
        levels = wire.encode(packet) if levels is None else levels
        assert 0 < len(levels) <= 256
        value = sum(x << (2 * i) for i, x in enumerate(levels))
        self.p.stdin.write(f"{gap} {window} {len(levels)} {value:x}\n")
        self.p.stdin.flush()
        self.now = self.ready()
        return [
            (int(t), int(a), int(h), int(p, 16), int(o, 16))
            for t, a, h, p, o in (line.split(",") for line in self.f.readlines())
        ]

    def close(self):
        self.p.stdin.write("0 0 0 0\n")
        self.p.stdin.close()
        tail = self.p.stdout.read()
        self.log.write(tail)
        self.log.close()
        self.f.close()
        assert self.p.wait() == 0 and "PASS active" in tail, tail


def strobes(rows):
    prev = 0
    bits = []
    for t, a, h, p, o in rows:
        if a and p & 8 and not prev & 8:
            bits.append((p >> 2) & 1)
        prev = p
    return bits


def trial(out, model):
    from .wire import SETUP, DATA0, token, data, bits

    bus = Bus(out, model, [sampler.build()])
    samples = [
        token(SETUP, 0),
        data(DATA0, bytes.fromhex("80 06 00 01 00 00 12 00")),
        data(DATA0, b"\xff" * 8),
        data(DATA0, bytes.fromhex("7f 3e fc 00 80 01 ff f8")),
    ]
    for offset in (1000, 6000, 11000, 16000):
        for packet in samples:
            gap = 2000000 + ((offset - bus.now) % 20000)
            observed = strobes(bus.send(packet, gap))
            assert observed == bits(packet), (offset, packet, observed, bits(packet))
    bus.close()
    print(model, "16/16 sampler packets", len(sampler.build()), "words")
