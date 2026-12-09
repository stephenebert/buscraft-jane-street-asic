# SPDX-License-Identifier: Apache-2.0
"""Reassemble, simulate or decode the live USB experiment from the checkout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import subprocess
from zipfile import ZipFile

from experiments.build7.census import receiver, run, timing, usb_signalling
from experiments.build7.census.bench import Bench, base, image
from experiments.build7.census.external.inventory import offline
from experiments.build7.census.external.runner import vcd
from . import check, firmware


def stimulus(values):
    # Pads 2 and 3 carry data and clock. Release data after the last falling edge.
    peer = [(0, 0xF2, 8)]
    for i, value in enumerate(values):
        start = i * check.PERIOD_NS + 1100
        for bit in range(8):
            t = start + bit * 600
            data = 0xF2 | (((value >> (7 - bit)) & 1) << 2)
            peer.extend([(t, data, 12), (t + 120, data | 8, 12), (t + 400, data, 12)])
        peer.append((start + 4800, 0xF2, 8))
    peer.append((len(values) * check.PERIOD_NS, 0xF2, 8))
    return peer


def decode(rows, values, out):
    annotations = run.outside("usb_signalling", rows, usb_signalling)
    raw = offline(
        "sigrok-cli",
        "-i",
        "-",
        "-I",
        "vcd:downsample=20:skip=0:compress=0",
        "-P",
        "usb_signalling:dp=P0:dm=P1:signalling=low-speed,usb_packet",
        "-A",
        "usb_packet",
        "--protocol-decoder-samplenum",
        payload=vcd(rows, [0, 1], 20),
    )
    base.save(out / "sigrok.json", annotations)
    (out / "stacked.txt").write_bytes(raw)
    check.inspect(rows, values, annotations, raw)
    print(f"PASS fresh sigrok reports for {out.name}, {len(values)} packets")


def timed_trial(root, views, corner, meta, words, events):
    sdf = views / (corner + ".sdf")
    assert base.digest(sdf.read_bytes()) == meta["adapted"]
    folder = root / corner
    folder.mkdir()
    (folder / "image.hex").write_text(image(words))
    (folder / "host.txt").write_text(base.stimulus_text(events))
    with (folder / "simulation.log").open("w") as log:
        subprocess.run(
            ["vvp", root / "timed.vvp", "+SDF=" + str(sdf), f"+SIZE={len(words)}"],
            cwd=folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    output = (folder / "simulation.log").read_text()
    warnings = [
        line
        for line in output.splitlines()
        if any(token in line.lower() for token in ("warning", "error", "fatal", "unable to"))
    ]
    assert len(warnings) == meta["skipped_sections"] == 3044
    assert all(line.endswith("TIMINGCHECK not supported.") for line in warnings)
    assert "verified_words=392 arms=1 engine=0" in output
    return (folder / "pins.csv").read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for results")
    parser.add_argument(
        "--simulate", choices=["rtl", "both", "timed"], help="regenerate the selected traces"
    )
    parser.add_argument("--decode", action="store_true", help="run the external decoders")
    parser.add_argument("--views", type=Path, help="adapted SDF directory for timed simulation")
    args = parser.parse_args()
    if args.simulate == "timed" and not args.views:
        parser.error("timed simulation needs --views")
    out = args.out.resolve()
    out.mkdir(parents=True)
    words = firmware.build()
    text = image(words).encode()
    receipt = json.loads((check.ROOT / "receipt.json").read_bytes())
    assert base.FREEZE["netlist"] == receipt["netlist"]
    assert base.digest(text) == receipt["image"]
    (out / "image.hex").write_bytes(text)
    with ZipFile(check.ROOT / "captures.zip") as z:
        assert text == z.read("image.hex")
        print("PASS 392 words match the saved image", flush=True)
        for name, values in [
            ("full", list(range(256))),
            ("subset", [0, 255, 127, 155, 204, 31, 240, 1]),
        ]:
            random.Random(int(receipt["image"][:16], 16)).shuffle(values)
            values.append(values[0])
            assert values == json.loads(z.read(name + "/bytes.json"))
            events = stimulus(values)
            model = "rtl" if name == "full" else "subset"
            assert base.stimulus_text(events).encode() == z.read(model + "/host.txt")
            reference = check.read_pins(z.read(model + "/pins.csv"))
            if name == "full":
                if args.simulate in ("rtl", "both"):
                    bench = Bench(out / "models", gates=args.simulate == "both")
                    assert bench.compare(words, events, out / "full") == reference
                    print("PASS fresh pin captures", bench.models)
                if args.decode:
                    (out / "full").mkdir(exist_ok=True)
                    decode(reference, values, out / "full")
                continue
            if args.simulate == "timed":
                views = args.views.resolve()
                meta = timing.compile_timed(views, out / "models")
                with ThreadPoolExecutor(3) as pool:
                    jobs = {
                        k: pool.submit(
                            timed_trial, out / "models", views, k, meta[k], words, events
                        )
                        for k in receipt["views"]
                    }
            for corner in receipt["views"]:
                data = z.read(corner + "/pins.csv")
                if args.simulate == "timed":
                    assert jobs[corner].result() == data
                    print("PASS fresh picosecond trace", corner)
                if args.decode:
                    folder = out / corner
                    folder.mkdir()
                    decode(receiver.samples(check.read_pins(data, "ps")), values, folder)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    main()
