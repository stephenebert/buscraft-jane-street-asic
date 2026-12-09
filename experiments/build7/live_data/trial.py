# SPDX-License-Identifier: Apache-2.0
"""Run both hidden values per role. Keep the raw input phase, both traces and the decoder record."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import BoundedSemaphore
from .bench import Bench, ROLES, base, build, grade, outside, response, stimulus, image
from .lock import OUT, inventory, read, validate, values
from ..census.run import catalogue

DECODERS = BoundedSemaphore(3)


def evaluate(role, x, other, rows, annotations):
    matched = bool(grade.check(role, annotations, x, rows))
    rejected = not grade.check(role, annotations, other, rows)
    return dict(decoded=matched, swapped_rejected=rejected)


def case(folder, bench, seed, role, i, replay=False, decode=True):
    pair = values(seed, role)
    x, other = pair[i], pair[1 - i]
    path = folder / role / str(i)
    words, end, original = build(role)
    events = stimulus(x, end)
    histories = []
    for model in ["rtl", "gates"]:
        loc = path / model
        if not replay:
            bench.run(words, events, loc, model)
        base.require((loc / "image.hex").read_text() == image(words), "binary mismatch")
        base.require(
            (loc / "host.txt").read_text() == base.stimulus_text(events),
            "wrong input file",
        )
        log = (loc / "simulation.log").read_text()
        base.require(
            f"verified_words={len(words)} arms=1 engine=0" in log
            and "FATAL" not in log,
            "missing loader readback",
        )
        rows = base.capture(loc / "pins.csv", events)
        base.require(
            all(a[0] < b[0] for a, b in zip(rows, rows[1:]))
            and all(0 <= n <= 255 for row in rows for n in row[1:]),
            "trace order or width",
        )
        histories.append(rows)
    pins = response(histories[1])
    record = dict(
        role=role,
        index=i,
        x=x,
        words=len(words),
        rows=len(histories[1]),
        pair_match=histories[0] == histories[1],
        scale=int(catalogue()[role]["scale"]),
    )
    target = path / "decoded.json"
    if decode:
        with DECODERS:
            try:
                ann = outside(role, pins, original)
            except (ValueError, RuntimeError) as error:
                ann = dict(error=str(error)[:500])
        if replay:
            base.require(ann == read(target), f"{role} fresh decoder differs")
        else:
            base.save(target, ann)
    else:
        ann = read(target)
    if isinstance(ann, dict):
        record.update(decoded=False, swapped_rejected=False, error=ann["error"])
    else:
        record.update(evaluate(role, x, other, pins, ann))
    record["pass"] = (
        record["pair_match"] and record["decoded"] and record["swapped_rejected"]
    )
    return record


def summarize(root, results):
    lock = read(OUT / "lock.json")
    report = {}
    for role in ROLES:
        spec = lock["programs"][role]
        if "unsupported" in spec:
            report[role] = dict(**spec, passed=False)
            continue
        tests = [results[role, i] for i in range(2)]
        mask = (1 << len(catalogue()[role]["channels"].split(","))) - 1
        # Exclude the stimulus and unassigned scratch wires when checking for a response change.
        histories = []
        for i, result in enumerate(tests):
            events = stimulus(result["x"], spec["end_ns"])
            raw = base.capture(root / role / str(i) / "gates/pins.csv", events)
            projected = []
            for t, _, _, pads, oe in response(raw):
                level = (pads & mask, oe & mask)
                if not projected or level != projected[-1][1:]:
                    projected.append((t, *level))
            histories.append(projected)
        changed = histories[0] != histories[1]
        report[role] = dict(
            words=spec["words"],
            changed=changed,
            tests=tests,
            passed=changed and all(t["pass"] for t in tests),
        )
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args()
    seed = validate(True)
    base.require(
        inventory.image() == read(OUT / "lock.json")["decoder_image"],
        "wrong decoder image",
    )
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    bench = Bench(work / "models")
    root = work / "captures"
    results = {}
    with ThreadPoolExecutor(args.jobs) as pool:
        tasks = {
            pool.submit(case, root, bench, seed, r, i): (r, i)
            for r in ROLES
            if "words" in read(OUT / "lock.json")["programs"][r]
            for i in range(2)
        }
        for job in as_completed(tasks):
            key = tasks[job]
            results[key] = result = job.result()
            print(len(results), key, result, flush=True)
    report = summarize(root, results)
    base.save(work / "report.json", report)
    print(
        "First submissions", sum(r["passed"] for r in report.values()), "/", len(report)
    )


if __name__ == "__main__":
    main()
