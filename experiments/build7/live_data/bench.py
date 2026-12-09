# SPDX-License-Identifier: Apache-2.0
"""Clock one unknown byte into engine 0, release the two pads and observe the response."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from ..census import draw, grade
from ..census.bench import Bench, image, base
from ..census.interface import new, op
from ..census.run import outside

ROLES = draw.verify()[:30]
RELEASE = 3600


def build(role):
    module = import_module(f"{__package__}.group_{'abc'[ROLES.index(role) // 10]}")
    original = import_module(f"experiments.build7.census.{role}")
    p = new()
    p.emit(op.count(8))
    p.label("live_input")
    p.emit(op.wait_pin(3, 0), op.wait_pin(3, 1), op.in_bit(2))
    p.branch("loop", "live_input")
    p.emit(op.wait_pin(3, 0), op.wait(99))
    module.emit(role, p)
    p.label("live_park")
    p.branch("jmp", "live_park")
    words = p.finish().words
    image(words)
    end = getattr(module, "END_NS", {}).get(role, original.END_NS)
    return words, end, original


def stimulus(x, end):
    events = [(0, 255, 0)]
    for i in range(8):
        data = 0xF3 | ((x >> (7 - i)) & 1) << 2
        t = 200 + 400 * i
        events.extend([(t, data, 12), (t + 200, data | 8, 12)])
    return events + [(3400, 247, 12), (RELEASE, 255, 0), (RELEASE + end, 255, 0)]


def response(rows):
    base.require(not any(row[4] for row in rows if row[0] <= RELEASE), "early drive")
    segment = [(t - RELEASE, h, d, p, e) for t, h, d, p, e in rows if t >= RELEASE]
    base.require(segment[0] == (0, 255, 0, 255, 0), "release")
    base.require(
        any(e for t, h, d, p, e in segment)
        and all(d == 0 for t, h, d, p, e in segment),
        "ownership",
    )
    return segment


def examples(args):
    bench = Bench(args.out / "models", gates=False)

    def try_role(role):
        words, end, options = build(role)
        for x in [53, 202]:
            case = args.out / role / str(x)
            rows = response(bench.run(words, stimulus(x, end), case, "rtl"))
            try:
                ann = outside(role, rows, options)
                base.save(case / "decoded.json", ann)
                passed = grade.check(role, ann, x, rows)
                print(role, len(words), hex(x), passed, flush=True)
            except Exception as e:
                print(role, hex(x), type(e).__name__, e, flush=True)

    with ThreadPoolExecutor(4) as pool:
        jobs = {role: pool.submit(try_role, role) for role in args.roles}
        for k, j in jobs.items():
            if j.exception():
                print(k, repr(j.exception()), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("roles", nargs="+", choices=ROLES)
    examples(parser.parse_args())
