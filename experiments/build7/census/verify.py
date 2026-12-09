# SPDX-License-Identifier: Apache-2.0
"""Verify the manifest, programs, raw captures, fields and swapped controls offline."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from . import draw, grade, run, supplement, receiver
from .wide import run as wide
from .bench import base, image
from .isolation import run as isolation
from .pxx1 import firmware, judge
from .pxx1.run import series

require = base.require
ROOT = base.ROOT / "results/build7/census"


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def paired(path, events):
    rtl = path / "rtl/pins.csv"
    require(rtl.read_bytes() == (path / "gates/pins.csv").read_bytes(), f"{path} pin mismatch")
    rows = base.capture(rtl, events)
    require(all(len(r) == 5 and all(0 <= v <= 255 for v in r[1:]) for r in rows), "pin width")
    return rows


def choices(path, role, fw, values, decoder, rec=None):
    histories = []
    counts = []
    for i, x in enumerate(values):
        d = path / str(i)
        rows = paired(d, run.stimulus(i, fw.END_NS))
        ann = read(d / "decoded.json")
        if decoder:
            require(ann == decoder(rows), f"{role} re-decode {i}")
        if rec is not None:
            require(
                rec["choices"][i]
                == dict(
                    payload=x,
                    rows=len(rows),
                    annotations=len(ann),
                    pins_sha256=digest(d / "rtl/pins.csv"),
                    decoded_sha256=digest(d / "decoded.json"),
                ),
                f"{role} capture receipt {i}",
            )
        require(grade.check(role, ann, x, rows), f"{role} wrong decoded value {i}")
        require(
            not grade.check(role, ann, values[1 - i], rows), f"{role} accepted swapped value {i}"
        )
        histories.append([(t, p & o, o) for t, _, _, p, o in rows])
        counts.append(len(rows))
    require(
        all(any(o for _, _, o in hist) for hist in histories) and histories[0] != histories[1],
        f"{role} passive selector only",
    )
    return sum(counts)


def verify_role(role, key, decode):
    fw, values, words = run.parameters(role, key)
    path = ROOT / "tasks" / role
    rec = read(path / "result.json")
    scale = int(run.catalogue()[role]["scale"])
    require(
        1 <= len(words) <= 512
        and rec["words"] == len(words)
        and rec["id"] == role
        and rec["image_sha256"] == base.digest(image(words).encode())
        and rec["netlist_sha256"] == base.FREEZE["netlist"]
        and rec["models"] == ["rtl", "gates"]
        and rec["clock_hz"] == 50_000_000
        and rec["sdf"] is False
        and rec["scale"] == scale
        and rec["values"] == list(values)
        and len(rec["choices"]) == 2,
        role + " metadata",
    )
    check = (lambda rows: run.outside(role, rows, fw)) if decode else None
    n = choices(path, role, fw, values, check, rec)
    return dict(id=role, words=len(words), rows=n, scale=scale)


def pxx(sigrok_dir=None):
    folder = ROOT / "pxx1"
    rec = read(folder / "result.json")
    bodies = list(judge.cases().values())
    rows = paired(folder, series(bodies))
    require(
        rec["models"] == ["rtl", "gates"]
        and rec["words"] == len(firmware.assemble()) == 445
        and rec["netlist_sha256"] == base.FREEZE["netlist"]
        and rec["clock_hz"] == 50_000_000
        and rec["payloads"] == [x.hex() for x in bodies]
        and rec["sdf"] is False
        and rec["image_sha256"] == base.digest(image(firmware.assemble()).encode())
        and rec["rows"] == len(rows)
        and rec["pins_sha256"] == digest(folder / "rtl/pins.csv"),
        "PXX1 metadata",
    )
    observed = judge.check_series(rows, bodies)
    observed["rejected"] = judge.negative_controls(rows)
    adapter = observed.pop("dsview")

    # Both receipts describe the same capture. Check their agreement even when
    # neither upstream runtime is available for a fresh decode.
    archived = read(folder / "upstream.json")
    cli = archived.pop("sigrok_cli", None)
    require(archived == rec["observations"], "PXX1 receipts disagree")
    dsview = archived.pop("dsview", None)
    require(observed == archived, "PXX1 pin decode and negative controls")
    require(
        isinstance(dsview, dict)
        and dsview.get("sha256") == judge.DECODER_SHA
        and dsview.get("decoded_bytes") == 99
        and dsview.get("complete_frames") == 4
        and dsview.get("final_frame_through_crc") is True,
        "PXX1 archived DSView summary",
    )
    require(
        isinstance(cli, dict)
        and cli.get("annotations") == 113
        and cli.get("decoder_sha256") == judge.DECODER_SHA
        and re.fullmatch("[0-9a-f]{64}", cli.get("stdout_sha256", ""))
        and re.fullmatch("[0-9a-f]{64}", cli.get("vcd_sha256", "")),
        "PXX1 archived sigrok-cli summary",
    )
    if adapter is None:
        print("SKIP PXX1 DSView Python adapter (set B7_PXX1_DECODER to pd.py)")
    else:
        require(adapter == dsview, "PXX1 DSView re-decode")
        print("PASS PXX1 DSView Python adapter")
    if sigrok_dir is None:
        print("SKIP PXX1 sigrok-cli (supply --sigrok-dir with the decoder files)")
    else:
        require(judge.sigrok(rows, sigrok_dir) == cli, "PXX1 sigrok-cli re-decode")
        print("PASS PXX1 sigrok-cli")
    print(
        f"PXX1: 445 words, {len(rows)} matching records, 5 checksum checks and 3 rejected mutations"
    )


def timing(key, decode):
    path = ROOT / "delay-inputs.json"
    require(
        digest(path) == read(ROOT.parent / "hx711-sdf.json")["input_manifest_sha256"],
        "delay inputs",
    )
    views = read(path)["views"]
    require(len(views) == 3, "corner count")
    for role in ("pxx1", "usb_signalling", "rgb_led_ws281x", "i2s"):
        for corner, meta in views.items():
            d = ROOT / "timing" / role / corner
            rows = receiver.read_ps(d / "pins.csv")
            if role == "pxx1":
                n = 4_500_000
                words = firmware.assemble()
                from .pxx1.run import feed

                wanted = feed(judge.cases()["upper"], n)
            else:
                fw, _, words = run.parameters(role, key)
                n = fw.END_NS
                wanted = run.stimulus(0, n)
            require(rows[-1][0] == 1000 * n + 2, "timed length")

            def changes(events):
                return [
                    (t, h, e)
                    for i, (t, h, e) in enumerate(events)
                    if not i or events[i - 1][1:] != (h, e)
                ]

            require(
                changes([(t // 1000, h, e) for t, h, e, _, _ in rows]) == changes(wanted),
                "timed inputs",
            )
            saved = None if role == "pxx1" else read(d / "decoded.json")
            metrics, ann = receiver.analyze(role, rows, key, None if decode else saved)
            rec = dict(
                role=role,
                corner=corner,
                image=base.digest(image(words).encode()),
                sdf=meta["adapted"],
                pins_sha256=digest(d / "pins.csv"),
                rows=len(rows),
                time_unit="ps",
                timingcheck_unsupported=meta["skipped_sections"],
                **metrics,
            )
            require(ann == saved and read(d / "result.json") == rec, f"{role} {corner} timing")
        print(role + ": three propagation-delay views verified")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Set B7_PXX1_DECODER to the pinned pd.py to rerun the PXX1 DSView Python adapter.",
    )
    parser.add_argument(
        "--decode",
        action="store_true",
        help="rerun catalogue decoders in Docker (PXX1 uses separate options)",
    )
    parser.add_argument(
        "--sigrok-dir",
        type=Path,
        help="rerun PXX1 sigrok-cli in Docker with pd.py and __init__.py from this directory",
    )
    parser.add_argument(
        "--pairing", action="store_true", help="also run BLS verification with py_ecc"
    )
    args = parser.parse_args()
    require(__debug__, "use Python without -O")
    require(sys.version_info >= (3, 11), "Python 3.11 or newer is required")
    base.check_inputs()
    reg = draw.load("beacon.json")["activity"]
    require(
        reg["activity_type"] == "branch_creation"
        and reg["after"] == "f0cd1d2a25253745fc2ce8a0a9405c66dc275039",
        "registration event",
    )
    order = draw.verify(args.pairing)
    key = bytes.fromhex((draw.HERE / "test-key.hex").read_text().strip())
    extra = sorted(set(run.catalogue()) - set(order))
    require(set(draw.load("handins.json")) == set(order + extra), "hand-ins")
    pxx(args.sigrok_dir)
    for name, roles in [("Draw", order[:30]), ("Undrawn", order[30:]), ("Prior work", extra)]:
        with ThreadPoolExecutor(4) as pool:
            report = list(pool.map(lambda r: verify_role(r, key, args.decode), roles))
        print(
            f"{name}: {len(report)}/{len(roles)} roles, {len(roles) * 2} swaps rejected, "
            f"{sum(r['rows'] for r in report):,} records per model, "
            f"{sum(r['scale'] > 1 for r in report)} time-scaled",
            flush=True,
        )
    for name, (role, fw, values) in supplement.CASES.items():
        decoder = (lambda rows: supplement.decode(name, rows)) if args.decode else None
        choices(ROOT / name, role, fw, values, decoder)
        print(f"{role}: both supplemental choices verified")
    path = isolation.HERE / "evidence"
    require(
        json.loads(
            json.dumps(isolation.verify(path, (isolation.receiver(), isolation.transmitter())))
        )
        == read(path / "result.json"),
        "isolation receipts",
    )
    wide.verify(wide.HERE / "evidence", True, rerun=args.decode)
    eligible = {
        r for r, v in draw.load("external/inventory.json").items() if v["status"] == "eligible"
    }
    require(eligible == set(order + extra) | set(wide.DURATION) | {"dcf77"}, "catalogue coverage")
    timing(key, args.decode)
    print("I²S: early and late boundaries rejected, next samples recovered, DAC unchanged")


if __name__ == "__main__":
    main()
