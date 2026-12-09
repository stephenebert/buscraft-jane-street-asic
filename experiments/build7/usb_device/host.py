# SPDX-License-Identifier: Apache-2.0
"""Endpoint-zero host transactions. Replies come only from sampled device pads."""

from bisect import bisect_right
from pathlib import Path
import json
from .wire import ACK, STALL, IN, OUT, SETUP, DATA0, DATA1, token, data, parse
from .endpoint import images, DEVICE, CONFIG
from .bench import Bus


def reply(rows):
    driven = [r for r in rows if r[4] & 3]
    if not driven:
        return b"", None
    start = driven[0][0]
    end = next(t for t, a, h, p, o in rows if t > start and not o & 3)
    times = [r[0] for r in driven]
    n = round((end - start) * 3 / 2000000)
    levels = [
        driven[bisect_right(times, start + (2 * i + 1) * 1000000 // 3) - 1][3] & 3
        for i in range(n)
    ]
    eop = next(t for t, a, h, p, o in reversed(rows) if a and h == 2)
    return parse(levels), start - eop


class Host:
    def __init__(self, folder, model, phase=None):
        self.phase = phase
        self.bus = Bus(folder, model, images())
        self.address = 0
        self.events = []
        self.history = []

    def send(self, packet, expect_reply=False):
        # Leave time for a maximal response, or just the turnaround timeout.
        window = (
            82000000
            if expect_reply
            else (21000000 if packet[0] in (DATA0, DATA1) else 0)
        )
        gap = 1400000
        if self.phase is not None:
            gap += (self.phase - self.bus.now - gap) % 20000
        rows = self.bus.send(packet, gap=gap, window=window)
        got, gap = reply(rows)
        self.events.append([packet.hex(), got.hex(), gap])
        print(*self.events[-1], flush=True)
        assert gap is None or 1333333 <= gap <= 5000000, gap
        return got

    def transfer(self, req, retry=False):
        assert len(req) == 8
        assert not self.send(token(SETUP, self.address))
        assert self.send(data(DATA0, req)) == bytes([ACK])
        result = b""
        if req[0] & 128:
            limit = int.from_bytes(req[6:], "little")
            pid = DATA1
            while len(result) < limit:
                part = self.send(token(IN, self.address), True)
                if part == bytes([STALL]):
                    return None
                assert part and part[0] == pid and 3 <= len(part) <= 11, part
                if retry:
                    assert self.send(token(IN, self.address), True) == part
                    retry = False
                assert not self.send(bytes([ACK]))
                result += part[1:-2]
                if len(part) < 11:
                    break
                pid ^= 0x88
            assert len(result) <= limit
            assert not self.send(token(OUT, self.address))
            assert self.send(data(DATA1)) == bytes([ACK])
        else:
            assert req[6:] == b"\0\0"
            status = self.send(token(IN, self.address), True)
            if status == bytes([STALL]):
                return None
            assert status == data(DATA1)
            assert not self.send(bytes([ACK]))
            if req[1] == 5:
                self.address = req[2]
        self.history.append([req.hex(), result.hex()])
        return result

    def close(self):
        self.bus.close()
        (self.bus.folder / "traffic.json").write_text(
            json.dumps(dict(events=self.events, transactions=self.history), indent=2)
            + "\n"
        )


def exercise(host):
    setup = token(SETUP, 0)
    req = bytes.fromhex("8006000100001200")
    for wrong in (
        token(SETUP, 3),
        token(SETUP, 0, 1),
        token(SETUP, 0, 2),
        setup[:2] + bytes([setup[2] ^ 8]),
    ):
        assert not host.send(wrong)
        assert not host.send(data(DATA0, req))
    assert not host.send(setup)
    damaged = data(DATA0, req)
    assert not host.send(damaged[:-1] + bytes([damaged[-1] ^ 1]))
    assert host.transfer(req, True) == DEVICE
    assert host.transfer(bytes.fromhex("0005020000000000")) == b""
    assert not host.send(setup)
    assert not host.send(damaged)
    assert host.transfer(req) == DEVICE
    assert host.transfer(bytes.fromhex("8006000200000900")) == CONFIG[:9]
    assert host.transfer(bytes.fromhex("8006000200001200")) == CONFIG
    assert host.transfer(bytes.fromhex("0009010000000000")) == b""


def run(folder, model, linux=False, phase=None):
    host = Host(folder, model, phase)
    try:
        if linux:
            from .linux import run as guest

            guest(host.transfer, folder / "guest")
        else:
            exercise(host)
    finally:
        host.close()


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("model", choices=["rtl", "gates", "slow"])
    cli.add_argument("--linux", action="store_true")
    cli.add_argument("--phase", type=int, choices=range(20000), metavar="PS")
    args = cli.parse_args()
    run(args.folder, args.model, args.linux, args.phase)
