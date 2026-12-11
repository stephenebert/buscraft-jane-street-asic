"""500 kHz SWD master, MEM-AP TAR and posted-read pin checker."""
from copy import deepcopy
from .native_peer import Peer, bits
from .native_trace_support import PinTrace, controls, ideal_trace

# The line-reset recovery reads a known fixture DPv1 DPIDR.
DPIDR = 0x2ba01477


def header(ap, read, addr):
    body = [ap, read, addr >> 2 & 1, addr >> 3 & 1]
    return [1, *body, sum(body) & 1, 0, 1]


def make(values, phase):
    peer = Peer(254, 1)
    peer.wait(phase)
    operations = []
    expectations = []

    def slot(val):
        start = peer.cycle
        levels = 252 | (2 if val is None else val << 1)
        drives = 1 if val is None else 3
        peer.hold(50, levels, drives)
        peer.hold(50, levels | 1, drives)
        return start+50  # Rising SWCLK at the center (in chip cycles).

    def idle(count):
        for _ in range(count):
            slot(0)

    def transfer(ap, read, addr, data=None, bad=False):
        h = header(ap, read, addr)
        if bad:
            h[5] ^= 1
        op = dict(ap=ap, read=read, addr=addr, bad=bad, request=[slot(b) for b in h])
        op["turn1"] = slot(None)
        op["ack"] = [slot(None) for _ in range(3)]
        if bad:
            op["turn2"] = slot(None)
        elif read:
            op["rdata"] = [slot(None) for _ in range(33)]
            op["turn2"] = slot(None)
        else:
            op["turn2"] = slot(None)
            payload = bits(data, 32, lsb=True)
            op["wdata"] = [slot(bit) for bit in payload + [sum(payload) & 1]]
            op["word"] = data
        operations.append(op)
        idle(8)
    idle(4)
    transfer(0, 0, 8, 0)  # SELECT = 0.
    for i, x in enumerate(values):
        word = 0x20000000 | (x << 2)
        transfer(1, 0, 4, word, bad=(i == 2))
        if i == 2:
            for _ in range(56):
                slot(1)
            idle(4)
            transfer(0, 1, 0)  # Successful DP read re-establishes packet framing.
            transfer(0, 0, 8, 0)
        else:
            previous = word
        transfer(1, 1, 4)
        transfer(0, 1, 12)
        expectations.append(previous)
    peer.set(252, 3)
    return peer.finish(250), dict(phase=phase, values=list(values),
                                   operations=operations, expected=expectations)


def number(lsb):
    return sum(val << i for i, val in enumerate(lsb))


def check(rows, meta):
    points, schedule = make(meta["values"], meta["phase"])
    trace = PinTrace(rows, points, 2)

    def receive(cycle):
        t = cycle * 20
        observed = set()
        for row in trace.within(t - 80, t + 81):
            observed.add(((row[3] >> 1) & 1, (row[4] >> 1) & 1))
        if len(observed) != 1:
            raise ValueError(f"SWDIO changed inside the 160 ns sampling aperture at {t} ns")
        return observed.pop()

    def bit(cycle, owns):
        value, driven = receive(cycle)
        if driven != owns:
            raise ValueError(f"bad target ownership at rising clock {cycle}")
        return value

    all_target_cells = set()
    ack_values, immediate, buffered = [], [], []
    for op in schedule["operations"]:
        req = [bit(c, 0) for c in op["request"]]
        if req[0] != 1 or req[6:] != [0, 1] or req[1:5] != [
                op["ap"], op["read"], op["addr"] >> 2 & 1, op["addr"] >> 3 & 1]:
            raise ValueError("wrong captured peer header")
        if bool((sum(req[1:6]) & 1)) != op["bad"]:
            raise ValueError("wrong captured request parity")
        bit(op["turn1"], 0)
        bit(op["turn2"], 0)
        ack = [receive(c) for c in op["ack"]]
        all_target_cells.update(op["ack"])
        ack_code = number([v for v, oe in ack])
        ack_drive = [oe for _, oe in ack]
        if op["bad"]:
            # On an invalid header the protocol-error response is no ACK. An
            # explicit legal non-OK status also meets the registered no-OK test.
            if ack_drive != [0, 0, 0] and not (ack_drive == [1, 1, 1] and ack_code in (2, 4)):
                raise ValueError(f"bad request elicited unexpected ACK {ack}")
            ack_values.append(f"non-OK:{ack_code}" if any(ack_drive) else "none")
            continue
        if ack_code != 1 or ack_drive != [1, 1, 1]:
            raise ValueError(f"expected target OK (1,0,0), got {ack}")
        ack_values.append("OK")
        if "wdata" in op:
            data = [bit(c,0) for c in op["wdata"]]
            if sum(data) & 1 or number(data[:32]) != op["word"]:
                raise ValueError("bad peer data/parity on write")
        if "rdata" in op:
            all_target_cells.update(op["rdata"])
            data = [bit(c,1) for c in op["rdata"]]
            word = number(data[:32])
            if sum(data) & 1:
                raise ValueError("bad parity in target read response")
            if op["ap"]:
                immediate.append(word)  # AP immediate read is discarded.
            elif op["addr"] == 0:
                if word != DPIDR:
                    raise ValueError(f"bad DPIDR after reset: {word:08x}")
            else:
                buffered.append(word)
    # No target outputs before/after its allowed slots. Half of the
    # turnaround interval around the target-owned group is available for IO.
    windows = []
    for edge in sorted(all_target_cells):
        a, b = (edge-50)*20, (edge+50)*20
        if windows and a == windows[-1][1]:
            windows[-1] = windows[-1][0], b
        else:
            windows.append((a,b))
    for i,(a,b) in enumerate(windows):
        # Leave the central setup/hold aperture of each turnaround released.
        windows[i] = a-900, b+900
    index = 0
    for row in rows:
        t, _, _, _, oe, _ = row
        while index < len(windows) and t >= windows[index][1]:
            index += 1
        if oe and (index == len(windows) or t < windows[index][0]):
            raise ValueError(f"unexpected SWDIO drive outside reply at {t} ns")
    if buffered != meta["expected"]:
        raise ValueError(f"RDBUFF returned {[hex(w) for w in buffered]}")
    return dict(acks=ack_values, direct_ap_words=immediate, buffered_words=buffered,
                invalid_write_kept_previous=buffered[1] == buffered[2])


def wrong(meta):
    changed = deepcopy(meta)
    changed["expected"][0] ^= 4
    return changed


def selftest():
    points, meta = make([0xf9, 0x30, 0x96, 0x04], 382)
    changes = []
    buf_index = 0
    for op in meta["operations"]:
        if op["bad"]:
            continue
        stream = list(zip(op["ack"], [1,0,0]))
        if "rdata" in op:
            if op["ap"]:
                value = 0
            elif op["addr"] == 0:
                value = DPIDR
            else:
                value = meta["expected"][buf_index]
                buf_index += 1
            result = bits(value,32,lsb=True)
            stream.extend(zip(op["rdata"], result+[sum(result)&1]))
        changes.extend([((c-40)*20, v<<1, 2) for c,v in stream])
        changes.append(((stream[-1][0]+48)*20, 0, 0))
    rows = ideal_trace(points, changes)
    controls(check, rows, meta, wrong)
    return check(rows, meta)


if __name__ == "__main__":
    print(selftest())
