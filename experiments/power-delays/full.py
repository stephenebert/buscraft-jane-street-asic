# SPDX-License-Identifier: Apache-2.0
"""Retain the leaf pins required by OpenSTA. Restore the original SDF aliases."""

from ..build7.blind.run import require
from ..build7.power.activity import WINDOW_PS
from .waveform import SHIFT, change

import re


def restore(header, names):
    inverse = {
        f"quad_instance_{i:04d}_alias".encode(): name.encode() for i, name in enumerate(names)
    }
    header, count = re.subn(
        rb"(?m)^(\$scope module )(quad_instance_\d+_alias) ",
        lambda m: m[1] + inverse[m[2]] + b" ",
        header,
    )
    require(count == len(inverse), "alias inverse")
    # Icarus times each scalar SRAM output separately. Reassemble its 16-bit
    # output from these ports, not the internal, pre-delay A_DOUT wire.
    tracking = {}
    groups = set()

    def convert(block):
        text = block[0]
        [vector] = re.findall(rb"\$var wire 16 (\S+) A_DOUT ", text)
        groups.add(vector)
        scalars = re.findall(rb"\$var wire 1 (\S+) A_DOUT_(\d+) ", text)
        require(len(scalars) == 16, "DOUT scalar count")
        for key, n in scalars:
            tracking[key] = (vector, 15 - int(n))
        return re.sub(rb"\$var wire 1 \S+ A_DOUT_\d+ \$end\n", b"", text)

    header = re.sub(
        rb"(?m)^\$scope module [^\n]+ \$end\n(?:\$var [^\n]+\n)*?\$var wire 1 \S+ A_DOUT_\d+ \$end\n(?:\$var [^\n]+\n)*",
        convert,
        header,
    )
    require(len(tracking) == 80 and len(groups) == 5, "five SRAMs")
    return header, tracking, groups


def emit(path, origin, aliases=None):
    raw = (path / "raw.vcd").read_bytes()
    header, body = raw.split(b"$enddefinitions $end\n", 1)
    header = header[header.index(b"$version") :]
    tracking, vectors = {}, set()
    if aliases:
        header, tracking, vectors = restore(header, aliases)
    start = origin + SHIFT
    bits = {key: bytearray(b"x" * 16) for key in vectors}
    state = {}
    pending = set()
    with (path / "activity.vcd").open("wb") as f:
        params, body = body.split(b"\n#", 1)
        body = b"#" + body
        f.write(header + b"$enddefinitions $end\n" + params + b"\n#0\n$dumpvars\n")
        previous = None
        for line in body.splitlines():
            if line.startswith(b"#"):
                t = int(line[1:]) - start
                if previous is None:
                    require(t == -SHIFT, "start")
                for key in sorted(pending):
                    value = bytes(bits[key])
                    if previous < 0:
                        state[key] = change(key, value)
                    else:
                        f.write(change(key, value))
                pending.clear()
                if previous is not None and previous < 0 <= t:
                    for value in state.values():
                        f.write(value)
                    f.write(b"$end\n")
                if t >= WINDOW_PS:
                    f.write(b"#%d\n" % WINDOW_PS)
                    return
                if t >= 0:
                    f.write(b"#%d\n" % t)
                previous = t
            elif line and not line.startswith(b"$"):
                if line.startswith(b"b"):
                    value, key = line[1:].split()
                else:
                    value, key = line[:1], line[1:]
                if key in tracking:
                    group, bit = tracking[key]
                    bits[group][bit] = value[0]
                    pending.add(group)
                elif key not in vectors:
                    if previous < 0:
                        # Preserve vector form even for a one-character b0 or bx.
                        state[key] = line + b"\n"
                    else:
                        f.write(line + b"\n")
        raise ValueError("incomplete VCD")


def suppress_pulses(root):
    """Sensitivity control. Keep X/Z, vectors, clock activity and final changes."""
    path = root / "filtered"
    path.mkdir(exist_ok=True)
    source = root / "timed/activity.vcd"
    header, body = source.read_bytes().split(b"#0\n$dumpvars\n", 1)
    initial, changes = body.split(b"$end\n", 1)
    values = {line[1:]: line[0] for line in initial.splitlines() if not line.startswith(b"b")}
    counts = [0, 0]
    with (path / "activity.vcd").open("wb") as out:
        out.write(header + b"#0\n$dumpvars\n" + initial + b"$end\n")

        def write(rows):
            events = {}
            for i, (t, line) in enumerate(rows):
                if line[:1] in (b"#", b"b"):
                    continue
                k = line[1:]
                before = values[k]
                values[k] = line[0]
                if before != line[0]:
                    events.setdefault(k, []).append((i, t, before, line[0]))
            keep = {}
            for key, group in events.items():
                # The core high phase begins 5 ns into the shifted window.
                # A complete clock cycle always has a fall outside this phase.
                if len(group) > 1 and all(
                    5000 <= t < 15000 and a in b"01" and b in b"01" for _, t, a, b in group
                ):
                    keep[key] = group[-1][0] if len(group) % 2 else None
                    counts[0] += 1
                    counts[1] += 2 * (len(group) // 2)
            for i, (_, line) in enumerate(rows):
                if line[:1] in (b"#", b"b") or keep.get(line[1:], i) == i:
                    out.write(line + b"\n")

        rows = []
        cycle = 0
        for line in changes.splitlines():
            if line.startswith(b"#"):
                nxt, phase = divmod(int(line[1:]), 20_000)
                if nxt != cycle:
                    require(nxt == cycle + 1, "skipped cycle")
                    write(rows)
                    rows = []
                    cycle = nxt
            rows.append((phase, line))
        require(cycle == 640 and len(rows) == 1, "truncated timed VCD")
        out.write(rows[0][1] + b"\n")
    return dict(affected_scalar_id_cycles=counts[0], suppressed_edges_across_hierarchy=counts[1])
