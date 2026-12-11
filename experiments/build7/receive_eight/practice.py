"""Optional public one-engine practice runner. Hidden grading uses RTL and gates."""
import argparse
from collections import Counter
from pathlib import Path

from model import Engine
from firmware import assemble
from tools import protocol_program as p


def run(host_path, output):
    words = list(assemble())
    p.validate_words(words, profile="flex-quad-wide-v1", instruction_set="word16-v1")
    image = "".join(f"{w:04x}\n" for w in words)
    Path("image.hex").write_text(image)
    events = []
    for line in host_path.read_text().splitlines():
        t,h,d = line.split()
        events.append((int(t),int(h,16),int(d,16)))
    machine = Engine(dict(enumerate(words)))
    memory = [0] * 512
    counts = Counter()
    initial = events[0][1] & 15
    meta = sync = initial
    last = None
    pos = 0
    host, drive = events[0][1:]
    with output.open("w") as f:
        f.write("cycle,ns,host,drive,pads,oe,out\n")
        def sample(ns):
            nonlocal last
            oe, out = machine.oe, machine.pins | 0x10
            pads = (host & ~oe) | (out & oe)
            row = (host, drive, pads, oe, out)
            if row != last or ns >= events[-1][0] * 20:
                f.write(f"{ns//20},{ns}," + ",".join(f"{v:02x}" for v in row) + "\n")
                last = row
        for tick in range(-33, events[-1][0]+1):
            if pos < len(events) and events[pos][0] == tick:
                _, host, drive = events[pos]
                pos += 1
                sample(tick*20)
            if tick == events[-1][0]:
                break
            raw = ((host & ~machine.oe) | (machine.pins & machine.oe)) & 15
            machine.step(sync, tick % 4 == 0, memory, counts)
            sync, meta = meta, raw
            if tick >= 0:
                sample(tick*20+10)
    print(f"{len(words)} words; engine running={machine.running}, fault={machine.fault}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("host", type=Path, nargs="?", default=Path("public.host"))
    ap.add_argument("output", type=Path, nargs="?", default=Path("practice.csv"))
    args = ap.parse_args()
    run(args.host, args.output)
