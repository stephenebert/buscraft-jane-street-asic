"""DALI control-gear peer and independent Manchester pin checker."""
from bisect import bisect_right
from copy import deepcopy

from .native_peer import Peer, bits, verify_ownership

HALF = 20_833  # chip clocks, 416.66 microseconds
LOW, HIGH = 0xFE, 0xFF


def make(values, phase):
    peer = Peer(idle=HIGH, drive=0)
    peer.wait(phase)
    frames = []

    def forward(address, data, reply):
        start = peer.cycle
        for bit in [1, *bits(address, 8), *bits(data, 8)]:
            for level in (1-bit, bit):
                peer.hold(HALF, HIGH if level else LOW, 0 if level else 1)
        peer.hold(4*HALF, HIGH, 0)
        frames.append({"start":start,"address":address,"data":data,"reply":reply})
        # Leave the complete legal return window, response plus inter-frame gap.
        gap = 66 if reply is not None else 22
        if address == 3:
            gap = 66
        peer.wait(gap*HALF)

    for i, byte in enumerate(values):
        forward(0xA3, byte, None)
        forward(3 if i==2 else 1, 0x98, None if i==2 else byte)
    return peer.finish(HALF), {"frames":frames}


def wrong(meta):
    other = deepcopy(meta)
    next(f for f in other["frames"] if f["reply"] is not None)["reply"] ^= 1
    return other


def check(rows, meta):
    verify_ownership(rows)
    times = [r[0] for r in rows]
    for t,h,d,p,oe,out in rows:
        if oe & ~1 or out & oe or (d & 1 and h & 1):
            raise ValueError(f"DALI must use open-drain pad 0 at {t} ns")
    half_ns = HALF*20
    # Decode each forward address and payload independently at the half-bit centers.
    def host(ns):
        row = rows[bisect_right(times,ns)-1]
        return int(not row[2] & 1)
    replies = []
    windows = []
    for frame in meta["frames"]:
        start = frame["start"]*20
        data = []
        for i in range(17):
            a = host(start + (4*i+1)*half_ns//2)
            b = host(start + (4*i+3)*half_ns//2)
            if a == b:
                raise ValueError("invalid forward Manchester cell")
            data.append(b)
        word = int("".join(str(x) for x in data),2)
        target = (1<<16)|(frame["address"]<<8)|frame["data"]
        if word != target or any(not host(start+(34+i)*half_ns+half_ns//2) for i in range(4)):
            raise ValueError(f"wrong forward telegram {word:05x}")
        if frame["reply"] is not None:
            end = start+38*half_ns
            windows.append((end+7*half_ns,end+22*half_ns,end+46*half_ns,frame["reply"]))

    # Transform the DUT driver's enable into its own physical falling/rising edges.
    changes = []
    last = False
    for row in rows:
        low = bool(row[4]&1)
        if low != last:
            changes.append((row[0],low))
            last = low
    for t,_ in changes:
        if not any(lo <= t <= final for lo,_,final,_ in windows):
            raise ValueError(f"unexpected DUT drive at {t} ns")
    for earliest,latest,final,expected in windows:
        edges = [(t,low) for t,low in changes if earliest <= t <= final]
        if not edges or not edges[0][1] or edges[0][0] > latest or edges[-1][1]:
            raise ValueError("backward frame omitted, late or unreleased")
        halves = []
        for (t,low),(end,_) in zip(edges,edges[1:]):
            width = end-t
            n = round(width/half_ns)
            if n not in (1,2) or abs(width-n*half_ns)>0.10*n*half_ns:
                raise ValueError("backward half-cell timing")
            halves.extend([int(not low)]*n)
        if len(halves) not in (17,18):
            raise ValueError("backward frame length")
        halves += [1]*(18-len(halves))
        if halves[:2] != [0,1] or any(a==b for a,b in zip(halves[::2],halves[1::2])):
            raise ValueError("backward Manchester framing")
        got = int("".join(str(b) for b in halves[3::2]),2)
        if got!=expected:
            raise ValueError(f"backward byte {got:02x}, expected {expected:02x}")
        replies.append({"start_ns":edges[0][0],"byte":got})
    return {"decoded_forward_frames":len(meta["frames"]), "backward_replies":replies,
            "unaddressed_query":"silent","input_parser":"independent Manchester pin parser"}
