"""ATA5577C direct-access peer and capture-based downlink/return checker."""
from bisect import bisect_right
from copy import deepcopy

from .native_peer import Peer, bits, verify_ownership

FIELD = 400   # 8 us, 125 kHz
HALF = 16*FIELD
ON, OFF = 0xfd, 0xfc  # pin 0 reader envelope, pin 1 tag modulation (passive low)


def make(values, phase):
    peer = Peer(idle=ON,drive=1)
    peer.wait(phase)
    requests = []
    for index,x in enumerate(values):
        address = 2 + (x % 5)
        valid = index != 2
        start = peer.cycle
        peer.hold(32*FIELD, OFF, 1)
        command = [1,0,0] + (bits(address,3) if valid else [])
        for bit in command:
            peer.hold((56 if bit else 24)*FIELD, ON, 1)
            peer.hold(12*FIELD, OFF, 1)
        release = peer.cycle
        peer.hold((256+32*32+64)*FIELD, ON, 1)
        requests.append({"start":start,"release":release,"end":peer.cycle,
                         "address":address if valid else None,"expected":address^0xa5 if valid else 0})
    return peer.finish(2*FIELD), {"requests":requests}


def wrong(meta):
    copied = deepcopy(meta)
    copied["requests"][0]["expected"] ^= 1
    return copied


def check(rows, meta):
    verify_ownership(rows)
    times = [r[0] for r in rows]
    field_ns = FIELD*20
    half_ns = HALF*20
    host_edges = []
    tag_edges = []
    before_host, before_tag = 1,0
    for t,host,drive,pads,oe,out in rows:
        if oe & ~2 or drive != 1:
            raise ValueError(f"unexpected T55xx pin ownership at {t} ns")
        reader = pads&1
        tag = (pads>>1)&1
        if reader != before_host:
            host_edges.append((t,reader))
            before_host=reader
        if tag != before_tag:
            tag_edges.append((t,tag))
            before_tag=tag
    observations = []
    for request in meta["requests"]:
        start,release,end = [20*request[k] for k in ("start","release","end")]
        events = [(t,lev) for t,lev in host_edges if start <= t <= release]
        if not events or events[0] != (start,0) or events[-1] != (release,1):
            raise ValueError("missing or mistimed start/end gap")
        intervals = [((t1-t0)/field_ns,lev) for (t0,lev),(t1,_) in zip(events,events[1:])]
        if intervals[0] != (32,0) or any(v!=(12,0) for v in intervals[2::2]):
            raise ValueError("wrong downlink field gaps")
        digits = []
        for width,level in intervals[1::2]:
            if level!=1 or not (16<=width<=32 or 48<=width<=64):
                raise ValueError("invalid downlink separation")
            digits.append(int(width>=48))
        if digits[:3] != [1,0,0]:
            raise ValueError("wrong page/opcode or fixed zero bit")
        address = None if len(digits)==3 else int("".join(map(str,digits[3:])),2)
        if address!=request["address"] or len(digits)!=(3 if address is None else 6):
            raise ValueError(f"unexpected direct-access address {address}")
        # The first rising edge from quiescent zero begins data bit 31 (zero).
        # A new reader gap interrupts repeated output of the preceding block.
        quiet = start+8*field_ns
        if (rows[bisect_right(times,quiet)-1][3]&2 or
                any(quiet<=t <release+64*field_ns and lev for t,lev in tag_edges)):
            raise ValueError("tag modulating during the downlink")
        edges = [(t,lev) for t,lev in tag_edges if release <= t < end]
        if not edges or not edges[0][1] or not 64*field_ns <= edges[0][0]-release <= 256*field_ns:
            raise ValueError("missing or mistimed first word")
        origin = edges[0][0]
        levels = []
        for i in range(64):
            lo = origin+i*half_ns+half_ns//8
            hi = origin+(i+1)*half_ns-half_ns//8
            row=rows[bisect_right(times,lo)-1]
            level=(row[3]>>1)&1
            if not row[4]&2:
                raise ValueError("tag modulation output is undriven")
            for change in rows[bisect_right(times,lo):bisect_right(times,hi)]:
                if not change[4]&2 or ((change[3]>>1)&1)!=level:
                    raise ValueError("unstable Manchester half cell")
            levels.append(level)
        pairs=list(zip(levels[::2],levels[1::2]))
        if any(x==y for x,y in pairs):
            raise ValueError("missing Manchester center transition")
        word = int("".join(str(y) for _,y in pairs),2)
        if word!=request["expected"]:
            raise ValueError(f"decoded block word {word:08x}, expected {request['expected']:08x}")
        observations.append({"mode":"regular" if address is None else "direct",
                             "block":1 if address is None else address,"word":word,"start_ns":origin})
    return {"blocks":observations,"input_parser":"independent gap/field separation parser",
            "response_parser":"independent sampled Manchester word"}
