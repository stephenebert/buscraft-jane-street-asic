# SPDX-License-Identifier: Apache-2.0
"""Extend the split-pin fixture at its peer boundary. The DUT is unmodified."""

import json
import os
from pathlib import Path
import subprocess

from ..blind import run as base
from ..can_transceiver import run as previous
from ..census.views import extract
from .trial import HERE, bindings

SLOW = "nom_slow_1p08V_125C"


def fixture(root):
    # Keep exactly the same reset, loader, termination checks and pin monitor.
    source = (previous.HERE / "can_tb.sv").read_text()

    def edit(old, new):
        nonlocal source
        base.require(source.count(old) == 1, "peer template changed: " + old)
        source = source.replace(old, new)

    edit("integer trace, e;", "integer trace, e; reg lost_bus; integer turn;")
    edit(
        "if (!competing) acknowledge",
        "lost_bus=!competing;\n            if (!competing) acknowledge",
    )
    edit("reg sample_bit;", "reg sample_bit; reg [7:0] payload;")
    # Disturb the final decoded CRC bit in the adapter only. Stuff checks
    # still see the unchanged wire. No forced signal or DUT state is used.
    edit(
        "crc={crc[13:0],1'b0} ^ ((crc[14]^sample_bit)",
        """
                    if (elapsed>=19 && elapsed<27) payload={payload[6:0],sample_bit};
                    crc={crc[13:0],1'b0} ^ ((crc[14]^sample_bit^(!enable && elapsed==41))""",
    )
    edit(
        'if (crc!==0) $fatal(1,"bad node CRC");',
        """if (enable && crc!==0) $fatal(1,"bad node CRC");
            if (!enable && crc!==15'h4599) $fatal(1,"bad adapter injection");
            $display("ADAPTER %02x %04x",payload,crc);""",
    )
    edit("if (enable) peer=0;", "if (crc===0) peer=0;")
    edit("    initial begin", (HERE / "adapter.vh").read_text() + "\n    initial begin")
    edit('`include "traffic.vh"', "for (turn=0;turn<13;turn=turn+1) exchange();")
    (root / "socket_tb.sv").write_text(source)


def compile_model(root, mode):
    root.mkdir(parents=True, exist_ok=False)
    base.check_inputs()
    lock = json.loads((HERE / "lock.json").read_text())
    base.require(bindings() == lock["images"], "firmware lock")
    base.require(base.digest((HERE / "PLAN.md").read_bytes()) == lock["contract_sha256"], "plan")
    base.extract_models(Path(os.environ["B7_PHYSICAL"]), root, True)
    previous.setup(root, False)
    (root / "traffic.vh").unlink()
    fixture(root)
    command = ["vvp", "can.vvp"]
    opts = ["-DFUNCTIONAL"]
    inputs = [root / p for p in base.RAM]
    expected = 0
    if mode == "rtl":
        inputs += [base.ROOT / "src" / p for p in base.RTL]
    elif mode == "gates":
        inputs += [root / p for p in (*base.CELLS, base.NET)]
    else:
        base.require(mode == "slow", "model")
        views = root / "views"
        extract(views)
        meta = json.loads((views / "inputs.json").read_text())
        opts = ["-gspecify", "-ginterconnect", "-Tmax"]
        inputs = [
            root / base.RAM[0],
            views / "sram.v",
            *(root / p for p in base.CELLS),
            views / "gates.v",
        ]
        for p in inputs:
            base.require(base.digest(p.read_bytes()) == meta["inputs"][p.name], p.name)
        sdf = views / (SLOW + ".sdf")
        base.require(base.digest(sdf.read_bytes()) == meta["views"][SLOW]["adapted"], "SDF")
        command += ["+SDF=" + str(sdf)]
        expected = meta["views"][SLOW]["skipped_sections"]
    with (root / "compile.log").open("w") as log:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *opts,
                "-s",
                "can_tb",
                "-I",
                base.LOADER.parent,
                "-I",
                base.ROOT / "src",
                "-o",
                "can.vvp",
                *inputs,
                "socket_tb.sv",
            ],
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    return command, expected
