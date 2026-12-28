"""Challenge the pin verifier with false captures, bypassing all digest checks."""

import check as v
from copy import deepcopy
from collections import defaultdict
from prepare import raw, split


def tests(D):
    work = D / "runs" / "real2"
    groups = v.load_pins(work)
    tr = raw()
    rom, _ = split(tr)
    original = v.slots(work)[:402]

    def audit(g, s):
        return v.check_scan(s, g, rom, 3, 0, defaultdict(list))

    audit(groups, original)
    v.training(groups[0], tr)
    results = {}

    def reject(label, func):
        try:
            func()
        except AssertionError as ex:
            results[label] = str(ex) or "rejected"
        else:
            raise ValueError("mutation accepted: " + label)

    # 17th decision is slot 60. Find a low reply during which only
    # the surviving device should drive. Forge an invisible second driver.
    i = next(r[0] for r in original[60:201] if r[5] == 1)
    g = deepcopy(groups)
    g[i] = [(t, m, b, d, h, 17 if oe else 0, po) for t, m, b, d, h, oe, po in g[i]]
    assert [(r[0], r[3]) for r in groups[i]] == [(r[0], r[3]) for r in g[i]] and groups[
        i
    ] != g[i]
    reject("extra low from the silent pad, unchanged DQ", lambda: audit(g, original))
    g = deepcopy(groups)
    # Common zero, one of two participants silently fails.
    g[10] = [(t, m, b, d, h, 1 if oe else 0, po) for t, m, b, d, h, oe, po in g[10]]
    reject("missing low hidden by peer", lambda: audit(g, original))
    s = list(original)
    s[10] = (*s[10][:4], 0, *s[10][5:])
    reject("false decoded sample", lambda: audit(groups, s))
    g = deepcopy(groups)
    t, *rest = g[0][21]
    g[0][21] = (t + 1000000, *rest)
    reject("one training edge altered by 1 us", lambda: v.training(g[0], tr))
    g = deepcopy(groups)
    j = next(j for j, r in enumerate(g[10]) if r[5])
    g[10][j] = g[10][j][:-1] + (1,)
    reject("drive high", lambda: audit(g, original))
    return results
