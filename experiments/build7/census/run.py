# SPDX-License-Identifier: Apache-2.0
"""Replay sealed hand-ins on public pins. Grade semantics separately."""

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from importlib import import_module
from pathlib import Path

from . import draw
from .bench import Bench, base, image
from .external.runner import decode


def catalogue():
    tasks = draw.roles()
    with (draw.HERE / "returning.tsv").open() as f:
        extra = {r["id"]: r for r in csv.DictReader(f, delimiter="\t")}
    if set(extra) != set("swd onewire_link can i2c jtag mdio ps2 spi uart wiegand".split()):
        raise ValueError("incorrect extra tasks")
    return {**tasks, **extra}


def stimulus(choice, end):
    # Only the passive pull on bit 3 differs. No actively driven fixture pins.
    if type(end) != int or not 0 < end < 500_000_000 or end % 20:
        raise ValueError("invalid capture duration")
    bias = 0xF7 | (choice << 3)
    return [(0, bias, 0), (end, bias, 0)]


def parameters(role, key):
    if role not in catalogue():
        raise ValueError("unregistered role")
    handin = draw.load("handins.json")[role]
    source = draw.HERE / (role + ".py")
    base.require(base.digest(source.read_bytes()) == handin["sha256"], "hand-in changed")
    values = draw.values(key, role)
    fw = import_module(f"{__package__}.{role}")
    words = fw.build(*values)
    return fw, values, words


def outside(role, rows, fw):
    spec = catalogue()[role]
    # The task sheet calls the sole Qi wire "data". sigrok calls it "qi".
    names = spec["channels"].split(",") if role != "qi" else ["qi"]
    factor = int(spec["scale"])
    scaled = [(t * factor, h, d, v, e) for t, h, d, v, e in rows]
    return decode(scaled, role, dict(zip(names, range(len(names)))), getattr(fw, "OPTIONS", {}))


def run_role(bench, role, key, target):
    fw, values, words = parameters(role, key)
    rec = dict(
        id=role,
        values=list(values),
        models=bench.models,
        clock_hz=50000000,
        words=len(words),
        scale=int(catalogue()[role]["scale"]),
        sdf=False,
        image_sha256=base.digest(image(words).encode()),
        netlist_sha256=base.FREEZE["netlist"] if "gates" in bench.models else None,
        choices=[],
    )
    for choice, x in enumerate(values):
        path = target / str(choice)
        events = stimulus(choice, fw.END_NS)
        rows = bench.compare(words, events, path)
        pins = path / "rtl/pins.csv"
        result = dict(rows=len(rows), pins_sha256=base.digest(pins.read_bytes()), payload=x)
        try:
            decoded = outside(role, rows, fw)
            base.save(path / "decoded.json", decoded)
            result.update(
                annotations=len(decoded),
                decoded_sha256=base.digest((path / "decoded.json").read_bytes()),
            )
        except (RuntimeError, ValueError) as error:
            result.update(decoder_error=str(error)[:480])
        rec["choices"].append(result)
    base.save(target / "result.json", rec)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("roles", nargs="*")
    ap.add_argument("--key", type=Path, default=draw.HERE / "test-key.hex")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--rtl-only", action="store_true")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    key = bytes.fromhex(args.key.read_text().strip())
    order = draw.verify()
    tasks = args.roles or order
    args.out.mkdir(parents=True, exist_ok=False)
    bench = Bench(args.out / "models", not args.rtl_only)
    failed = []
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(run_role, bench, k, key, args.out / k): k for k in tasks}
        for f in as_completed(futures):
            name = futures[f]
            try:
                r = f.result()
                print(
                    name,
                    r["words"],
                    [c.get("annotations", c.get("decoder_error")) for c in r["choices"]],
                    flush=True,
                )
            except Exception as exc:
                print(name, type(exc).__name__, str(exc), flush=True)
                failed.append(name)
    if failed:
        raise SystemExit("Could not finish: " + ", ".join(failed))


if __name__ == "__main__":
    main()
