"""Synthetic controls for the pin checker, never scored as DUT simulations."""
from ..profiles import microwire


def control():
    points, meta = microwire.make([0x74,0x18,0xfb,0x2d], 333)
    host = {c*20:(h,d) for c,h,d in points}
    changes = {}
    selected, rising, old, reads = 0, 0, 0, 0
    for t,(h,d) in host.items():
        if h & 1 and not old & 1:
            selected += 1
            rising = 0
        if h & 1 and h & 2 and not old & 2:
            rising += 1
            if selected%2 == 0 and rising >= 10:
                byte = meta["readback"][selected//2-1]
                bit = 0 if rising==10 else (byte >> (18-rising)) & 1
                changes[t+100] = (8,8*bit)
        if old & 1 and not h & 1 and selected%2 == 0:
            changes[t+100] = (0,0)
        old = h
    oe, out = 0, 0
    rows = []
    for t in sorted(host.keys() | changes.keys()):
        if t in host:
            h,d = host[t]
        if t in changes:
            oe,out = changes[t]
        rows.append((t,h,d,(h&~oe)|(out&oe),oe,out))
    result = microwire.check(rows,meta)
    assert result["readback"] == [0x74,0x18,0x18,0x2d]
    for test, expectation in ((rows,microwire.wrong(meta)), ([(t,h,d,h,0,0) for t,h,d,p,o,v in rows],meta)):
        try:
            microwire.check(test,expectation)
        except ValueError:
            continue
        raise AssertionError("checker accepted a negative control")


if __name__ == "__main__":
    control()
    print("Microwire pin oracle accepted the ideal readbacks and rejected both altered replies.")
