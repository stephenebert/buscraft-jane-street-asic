# SPDX-License-Identifier: Apache-2.0
"""Check direct 1 ps Build 7 benches at compile time and on every timed run."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
MANIFEST = HERE.parents[1] / "results/build7/census/delay-inputs.json"
MANIFEST_SHA = "3f2d5d47ab6484e818f552b3b9413f34670eeb3b65924d410466329008243481"
# The temporary Icarus-specific inputs used for the paired wire experiment.
WIRE_PS_SHA = {
    "nom_fast_1p32V_m40C": "015d460e68dd2ecf4209937644cccd0ff2895326ac23c680f48de4a0aa325d22",
    "nom_typ_1p20V_25C": "22389538d5ec6cba1516846a7859f4680863628d4de80770cc5cd72f540372d8",
    "nom_slow_1p08V_125C": "8901a9c2a86dec417510b6c4931b5071c2a55d1d0b3b49ff16f230494e2c2dd5",
}
GOOD = (223, 303, 479, 559, 759)
CELL_ONLY = (0, 80, 80, 160, 160)
TRIPLE = re.compile(rb"\((\d+\.\d{3}):(\d+\.\d{3}):(\d+\.\d{3})\)")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def instrument(source, dut="dut", macro=None):
    """Insert one guard in the caller module of a direct 1 ps timed bench."""
    require(re.fullmatch(r"\w+(\.\w+)*", dut), "invalid instance path")
    calls = list(re.finditer(r"\$sdf_annotate\s*\([^,]+,\s*([\w.]+)\s*\)", source))
    require(len(calls) == 1 and calls[0][1] == dut, "expected one annotation on " + dut)
    start = calls[0].start()
    scales = re.findall(r"`timescale\s+(\w+)\s*/\s*(\w+)", source[:start])
    require(scales and scales[-1] == ("1ps", "1ps"), "requires a 1ps/1ps caller")
    end = re.search(r"(?m)^\s*endmodule\b", source[start:])
    require(
        end and "bc_wire_proof" not in source and "wire_guard.vh" not in source,
        "missing endmodule or duplicate wire guard",
    )
    pos = start + end.start()
    guard = (HERE / "wire_guard.vh").read_text().replace("dut.", dut + ".")
    if macro is not None:
        require(re.fullmatch(r"\w+", macro), "invalid conditional macro")
        guard = "`ifdef " + macro + "\n" + guard + "`endif\n"
    return source[:pos] + "\n" + guard + source[pos:]


def _wire_numbers(raw):
    """Convert only min:typ:max interconnect tuples, keeping all other bytes intact."""
    require(raw.count(b"(TIMESCALE 1ns)") == 1, "expected one 1 ns declaration")

    def triple(match):
        # Three fixed decimals of ns in these files, no floating point rounding.
        vals = (str(int(x.replace(b".", b""))).encode() for x in match.groups())
        return b"(" + b":".join(vals) + b")"

    output = []
    for line in raw.splitlines(keepends=True):
        if b"(INTERCONNECT " in line:
            line, n = TRIPLE.subn(triple, line)
            require(n in (1, 2), "unrecognized or already converted wire tuple")
        output.append(line)
    return b"".join(output)


def _probe_trace(work, vvp, raw):
    (work / "probe.sdf").write_bytes(raw)
    output = subprocess.check_output(
        [vvp, "probe.vvp"], cwd=work, stderr=subprocess.STDOUT, text=True, timeout=15
    )
    nodes = {letter: [] for letter in "abcde"}
    for line in output.splitlines():
        if "$finish called" in line:
            continue
        parts = line.split()
        require(len(parts) == 3 and parts[0] in nodes, "unexpected simulator output: " + line)
        samples = nodes[parts[0]]
        require(parts[2] == str(len(samples) % 2), "incorrect probe level")
        samples.append(int(parts[1]) - 1 - len(samples) * 10000)
    require(
        all(len(seq) == 3 and len(set(seq)) == 1 for seq in nodes.values()),
        "missing or inconsistent probe events",
    )
    return tuple(seq[0] for seq in nodes.values())


@lru_cache(maxsize=8)
def _calibrate(compiler, runtime):
    raw = (HERE / "probe.sdf").read_bytes()
    modes = set()
    with TemporaryDirectory() as temp:
        work = Path(temp)
        for extra in ([], ["-DNAMED_FORK"]):
            subprocess.run(
                [
                    compiler,
                    "-g2012",
                    "-gspecify",
                    "-ginterconnect",
                    "-Tmax",
                    "-s",
                    "tb",
                    *extra,
                    "-o",
                    "probe.vvp",
                    HERE / "probe.sv",
                ],
                cwd=work,
                check=True,
                timeout=30,
            )
            trace = _probe_trace(work, runtime, raw)
            if trace == GOOD:
                modes.add("native")
            elif trace == CELL_ONLY and _probe_trace(work, runtime, _wire_numbers(raw)) == GOOD:
                modes.add("wire-ps")
            else:
                raise ValueError(f"Unrecognized SDF behavior at probe nodes {trace}")
    require(len(modes) == 1, "timing depends on the probe hierarchy")
    return modes.pop()


def calibrate(iverilog="iverilog", vvp="vvp"):
    """The simulator must reproduce both edges at all five reference nodes."""
    tools = [shutil.which(os.fspath(cmd)) for cmd in (iverilog, vvp)]
    require(all(tools), "iverilog and vvp are required")
    return _calibrate(*(os.path.abspath(t) for t in tools))


def _registered_view(raw):
    # Whitelist exact native SDFs. A runtime copy must never be converted twice.
    table = MANIFEST.read_bytes()
    require(sha256(table).hexdigest() == MANIFEST_SHA, "changed timing manifest")
    h = sha256(raw).hexdigest()
    for name, data in json.loads(table)["views"].items():
        if h == data["adapted"]:
            return name
    raise ValueError("expected an unmodified Build 7 adapted SDF from the timing manifest")


def _clock_wire(raw):
    arcs = [line for line in raw.splitlines() if b"(INTERCONNECT clk clkbuf_regs_0_clk.A " in line]
    require(len(arcs) == 1, "missing or ambiguous clock wire")
    values = TRIPLE.findall(arcs[0])
    require(len(values) == 2, "expected distinct rise and fall triples")
    return tuple(int(arc[2].replace(b".", b"")) for arc in values)


@dataclass(frozen=True)
class RuntimeView:
    path: Path
    mode: str
    guard_args: tuple

    @property
    def plusargs(self):
        return ("+SDF=" + str(self.path), *self.guard_args)


@contextmanager
def verified_sdf(sdf_path, *, iverilog="iverilog", vvp="vvp"):
    """Supply one ephemeral view and verify the guard executed in the actual simulation."""
    path = Path(sdf_path)
    raw = path.read_bytes()
    name = _registered_view(raw)
    rise, fall = _clock_wire(raw)
    mode = calibrate(iverilog, vvp)
    if mode == "wire-ps":
        raw = _wire_numbers(raw)
        require(sha256(raw).hexdigest() == WIRE_PS_SHA[name], "runtime view changed")
    with TemporaryDirectory() as temp:
        work = Path(temp)
        proof = work / "clock.txt"
        view = work / path.name
        require(view != proof, "invalid SDF filename")
        view.write_bytes(raw)
        args = (f"+WIRE_PROOF={proof}", f"+WIRE_RISE_PS={rise}", f"+WIRE_FALL_PS={fall}")
        yield RuntimeView(view, mode, args)
        if not proof.is_file() or proof.read_text() != f"{rise} {fall}\n":
            raise RuntimeError("No matching clock-wire measurement from the timed executable")


def run_verified(args, *, iverilog="iverilog", **kwargs):
    """Like subprocess.run, replacing a single +SDF= in a guarded vvp invocation."""
    cmd = list(args)
    indices = [i for i, arg in enumerate(cmd) if os.fsdecode(arg).startswith("+SDF=")]
    if not indices:
        return subprocess.run(cmd, **kwargs)
    require(
        len(indices) == 1 and not any(os.fsdecode(a).startswith("+WIRE_") for a in cmd),
        "expected one +SDF and no custom wire arguments",
    )
    require(not kwargs.get("shell") and not kwargs.get("executable"), "invoke vvp directly")
    i = indices[0]
    folder = Path(kwargs.get("cwd") or ".").resolve()
    path = folder / os.fsdecode(cmd[i])[5:]
    exe = os.fsdecode(cmd[0])
    if os.path.dirname(exe):
        exe = folder / exe
    with verified_sdf(path, iverilog=iverilog, vvp=exe) as view:
        cmd[i : i + 1] = view.plusargs
        kwargs.setdefault("check", True)
        return subprocess.run(cmd, **kwargs)
