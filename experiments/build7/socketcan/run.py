# SPDX-License-Identifier: Apache-2.0
"""Exchange slcan frames with one guest, with the simulator paused during host I/O."""

import argparse
from bisect import bisect_right
import json
from contextlib import nullcontext
from pathlib import Path
import re
import subprocess

from ..can_arbitration.run import wire
from ..can_arbitration.check import BIT, decode, require
from ..can_transceiver.check import read
from .bench import compile_model
from .trial import messages


def adapter_frame(path, byte):
    """Forward the identifier and data from the most recent peer-ACKed frame."""
    rows = read(path)
    times = [r[0] for r in rows]
    idle = 0
    last = 1
    starts = []
    for t, _, _, _, rx, _ in rows:
        if rx != last:
            if rx:
                idle = t
            elif t - idle >= 10 * BIT:
                starts.append(t)
            last = rx
    # A losing adapter may itself have retried since it ACKed the node.
    for st in reversed(starts[-2:]):
        samples = [rows[bisect_right(times, st + i * BIT + BIT // 2) - 1] for i in range(56)]
        n, can_id, value, _, residue, _ = decode([row[4] for row in samples])
        if samples[n + 1][2] == 0 and samples[n + 1][3] == 1:
            require(residue == 0 and value == byte, "pin decoder vs adapter")
            return f"t{can_id:03X}1{value:02X}\r".encode()
    raise ValueError("no valid node frame")


def session(root, mode, guest_build):
    command, expected = compile_model(root, mode)
    if guest_build:
        from .guest.run import Guest

        linux = Guest(guest_build.resolve(), root / "guest")
    else:
        linux = nullcontext()
    history = []
    with (
        linux as guest,
        (root / "log").open("w") as log,
        subprocess.Popen(
            command,
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        ) as vvp,
    ):
        pending = None
        warnings = 0

        def wait_for(token):
            nonlocal warnings
            answers = []
            for line in vvp.stdout:
                log.write(line)
                if "WARNING" in line.upper():
                    require(
                        line.rstrip().endswith("TIMINGCHECK not supported."), "unexpected warning"
                    )
                    warnings += 1
                if line.startswith("ADAPTER "):
                    _, data, residue = line.split()
                    answers.append([int(data, 16), int(residue, 16)])
                if line.strip() == token:
                    log.flush()
                    return answers
            raise RuntimeError("missing " + token + ", see " + str(root / "log"))

        try:
            for index, item in enumerate(messages() + [None]):
                require(not wait_for("READY"), "unscheduled traffic")
                raw = None
                if item is not None:
                    ident, value = item
                    raw = (
                        guest.send(ident, value)
                        if guest
                        else f"t{ident:03X}1{value:02X}\r".encode()
                    )
                    require(
                        re.fullmatch(rb"t[0-7][0-9A-Fa-f]{2}1[0-9a-fA-F]{2}\r", raw), "slcan frame"
                    )
                    sent = int(raw[1:4], 16), int(raw[5:7], 16)
                    require(sent == item, "Linux transmit")
                    bits = wire(*sent, bad=index == 1)
                    op = int(index >= 2)
                else:
                    bits, op = "0", 2
                print(op, len(bits), bits, file=vvp.stdin, flush=True)
                seen = wait_for("DONE")
                expected_rx = [] if index < 2 else [[pending, 0]]
                if op == 2:
                    expected_rx.insert(0, [pending, 0x4599])
                require(seen == expected_rx, f"round {index}: got {seen} expected {expected_rx}")
                replies = []
                for data, residue in seen:
                    if residue:
                        continue
                    frame = adapter_frame(root / "events.csv", data)
                    if guest:
                        guest.receive(frame)
                    replies.append(frame.decode())
                if guest:
                    guest.quiet()
                if item is not None and index != 1:
                    pending = item[1] ^ 0xA5
                history.append(
                    dict(send=raw.decode() if raw else None, adapter=seen, receive=replies)
                )
                print(mode, index, history[-1], flush=True)
            require(not wait_for("PASS engines active"), "unexpected reply")
            for line in vvp.stdout:
                log.write(line)
            require(vvp.wait() == 0 and warnings == expected, "simulator status")
        finally:
            if vvp.poll() is None:
                vvp.kill()
    (root / "session.json").write_text(
        json.dumps(
            dict(
                guest=bool(guest_build), model=mode, skipped_timing_checks=warnings, steps=history
            ),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--guest-build", type=Path, help="omit for deterministic serial replay without Linux"
    )
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--mode", choices=["rtl", "gates", "slow"], required=True)
    args = p.parse_args()
    session(args.out.resolve(), args.mode, args.guest_build)
