"""Construct *incoming* one-way role traces from separately frozen transmitters.

The decoder runs on the external input levels at the selected wire rate. It
does not inspect the receiver's program or the report emitted by that program.
Native, bidirectional roles require a separate host/turnaround implementation.
"""
from collections import Counter
import csv
from importlib import import_module
import json
from pathlib import Path
import runpy
import sys


def source_tree(path):
    global Engine, catalogue, decode, grade, image
    root = Path(path).resolve()
    sys.path.insert(0, str(root))
    Engine = runpy.run_path(str(root / "test/build7_reference/model.py"))["Engine"]
    census = import_module("experiments.build7.census.run")
    catalogue = census.catalogue()
    catalogue["dcf77"] = {"channels": "data", "scale": "1"}
    decode = census.decode
    grade = import_module("experiments.build7.census.grade").check
    image = import_module("experiments.build7.census.external.inventory").image


def catalog_wave(role, x):
    """Return (cycle, levels, peer_drive) at the archived 50 MHz emitter rate."""
    entry = catalogue[role]
    module = import_module(f"experiments.build7.census.{role}")
    words = list(module.build(x, x))
    mem = [0] * 512
    counts = Counter()
    machine = Engine(dict(enumerate(words)))
    channels = entry["channels"].split(",")
    # The report uses pad 3. The historical TLC5620 LDAC pin was
    # permanently low; wire it as a virtual tie-low in the input decoder.
    mask = 7 if role == "tlc5620" else (1 << len(channels)) - 1
    stop = module.END_NS // 20
    # Input 3 was the old transmitter's passive selector. Both branches
    # carry x. The report wire at the DUT is independently pulled high.
    host = 0xf7
    meta = synced = host
    prior = (host & mask) | (255 & ~mask)
    points = [(0, prior, 0)]
    cycle = 0
    while cycle < stop:
        before = (machine.pins & machine.oe) | (host & ~machine.oe)
        machine.step(synced, cycle % 4 == 0, mem, counts)
        synced, meta = meta, before
        if not machine.running:
            raise ValueError(f"historical transmitter stopped at {machine.pc}")
        drive = machine.oe & mask
        pins = ((machine.pins & drive) | (host & ~drive)) & mask
        levels = pins | (255 & ~mask)
        cycle += 1
        if points[-1][1:] != (levels, drive):
            points.append((cycle, levels, drive))
        if machine.image.get(machine.pc) == 0x3000 + machine.pc:
            break
        if machine.delay and not machine.watchdog:
            skip = min(machine.delay, stop - cycle)
            if skip >= 2:
                meta = synced = (machine.pins & machine.oe) | (host & ~machine.oe)
                cycle += skip
                machine.delay -= skip
    end = stop
    if points[-1][0] >= end:
        raise ValueError("no terminal sample beyond last input transition")
    points.append((end, *points[-1][1:]))
    if role != "wiegand":
        # Present a real stable line idle before the first packet. The historic
        # trace also recorded weak simulated pulls before enabling its transmitter.
        # The receiver sees the established line, including for idle-low roles.
        points[0] = (0, *points[1][1:])
        points.pop(1)
    return points


def write_host(path, points):
    with Path(path).open("w") as stream:
        for cycle, value, driven in points:
            stream.write(f"{cycle} {value:02x} {driven:02x}\n")


def captured(path):
    with Path(path).open() as stream:
        rows = csv.DictReader(stream)
        return [(int(r["ns"]), int(r["host"], 16), int(r["drive"], 16),
                 int(r["pads"], 16), int(r["oe"], 16)) for r in rows]


def project_value(role, x):
    if role == "morse":
        return x % 10
    if role == "pwm":
        return 20 + x % 61
    if role == "stepper_motor":
        return 3 + x % 8
    if role == "ir_rc5":
        return x % 64
    if role == "dcf77":
        return x % 60
    return x


def request_audit(role, x, rows, negative=False):
    """Independently decode driven request pins and try a changed field.

    An empty decoder stream is a meaningful result for an interrupted frame.
    A missing program, failed subprocess, or invalid sampler is an error.
    """
    module = import_module(f"experiments.build7.census.{role}")
    channels = catalogue[role]["channels"].split(",") if role != "qi" else ["qi"]
    try:
        if role == "dcf77":
            scaled = [(t * module.SCALE, h, d, p, o) for t, h, d, p, o in rows]
            annotations = decode(scaled, role, {"data": 0}, step_ns=1_000_000)
        else:
            scale = int(catalogue[role]["scale"])
            timed = [(t * scale, h, d, p, o) for t, h, d, p, o in rows]
            pinmap = {n: i for i, n in enumerate(channels)}
            if role == "tlc5620":
                pinmap["ldac"] = 4
                timed = [(t, h, d, p & ~16, o) for t, h, d, p, o in timed]
            annotations = decode(timed, role, pinmap, getattr(module, "OPTIONS", {}))
    except ValueError as error:
        if str(error) != "the selected decoder produced no annotations":
            raise
        annotations = []
    wrong = next(n for n in range(256) if project_value(role, n) != project_value(role, x))
    # This historic grader expects the transmitter's OE for the step count.
    # Here, the transmitter is the independent external peer.
    driven = [(t, h, d, p, d) for t, h, d, p, o in rows]

    def checked(candidate):
        if role == "dcf77":
            candidate %= 60
        return bool(grade(role, annotations, candidate, driven))

    requested, changed = checked(x), checked(wrong)
    # Decode all admissible fields so a truncated request that accidentally
    # forms a *different* valid frame cannot count as the negative control.
    candidates = {}
    for candidate in range(256):
        candidates.setdefault(project_value(role, candidate), candidate)
    decoded_fields = [field for field, byte in candidates.items() if checked(byte)]
    passed = decoded_fields == ([] if negative else [project_value(role, x)])
    return {"decoder_image": image(), "negative": negative, "input_raw": x,
            "input_field": project_value(role,x), "requested_field_decoded": requested,
            "changed_raw": wrong, "changed_field": project_value(role,wrong),
            "changed_field_decoded": changed, "decoded_fields": decoded_fields, "passed": passed,
            "annotation_count": len(annotations), "annotations": annotations}


def inspect_inputs(role, x, rows, path, negative=False):
    result = request_audit(role, x, rows, negative)
    Path(path).write_text(json.dumps(result, indent=2) + "\n")
    return result["passed"]


def drive_rows(points):
    # The grade's last field requests sender OE for some old tasks. Here
    # it is peer drive. Full observed-pin captures retain the DUT OE.
    return [(t * 20, h, d, h, d) for t, h, d in points]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("role")
    parser.add_argument("value", type=lambda v: int(v, 0))
    parser.add_argument("out", type=Path)
    parser.add_argument("--inspect-capture", type=Path)
    args = parser.parse_args()
    source_tree(args.repo)
    args.out.mkdir(exist_ok=True, parents=True)
    if args.inspect_capture:
        rows = captured(args.inspect_capture)
    else:
        points = catalog_wave(args.role, args.value)
        write_host(args.out / "host.txt", points)
        rows = drive_rows(points)
    ok = inspect_inputs(args.role, args.value, rows, args.out / "request.sigrok.json")
    print(args.role, "request decoder pass" if ok else "request decoder failed")
    sys.exit(0 if ok else 1)
