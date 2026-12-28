"""Check two live RTL recordings and six routed replays without a simulator."""

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

if not __debug__:
    raise SystemExit("Run without Python optimization so all checks are active.")

import check
import negative
import prepare

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
import firmware

ARCHIVE = HERE / "recordings.zip"
DIGEST = "2fdeeba0df3dd165ae63f027e4ab05a3f8a659a76dfa95a2588a2893701003d7"
RUNS = ("real2", "control2", "fast3", "fast2", "typ3", "typ2", "slow3", "slow2")


def check_inputs(work):
    build = check.read(work / "sim/build.json")
    assert build["calibration"] == "wire-ps"
    timing = work / "sim/delay-inputs.json"
    assert check.sha(timing) == check.sha(
        REPO / "results/build7/census/delay-inputs.json"
    )
    assert check.sha(timing) == build["helpers"]["delay-inputs.json"]
    manifest = check.read(timing)
    for name, expected in manifest["inputs"].items():
        if name != "tt_um_stephen_ebert_flex6.nl.v":
            assert build["inputs"][name] == expected
    for name, view in manifest["views"].items():
        assert build["inputs"][name + ".sdf"] == view["adapted"]
    for name in ("flex_core.v", "flex_loader.v", "flex_top_6.v", "shared_sram.v"):
        assert check.sha(REPO / "src" / name) == build["inputs"][name], name
    for name in ("wire_delay.py", "wire_guard.vh", "probe.sv", "probe.sdf"):
        assert (
            check.sha(REPO / "experiments/wire-delay" / name) == build["helpers"][name]
        )
    assert check.sha(work / "sim/guarded.sv") == build["outputs"]["guarded.sv"]
    assert check.sha(HERE / "bench.sv") == build["inputs"]["bench.sv"]

    # Compare original hashes for all raw observations except path-shortened logs.
    for line in (work / "original.sha256").read_text().splitlines():
        digest, name = line.split(None, 1)
        if name.startswith("runs/") and Path(name).name not in (
            "inputs.json",
            "complete.json",
            "sim.log",
        ):
            assert check.sha(work / name) == digest, name
        if name.startswith("linux/") and (HERE / name).is_file():
            assert check.sha(HERE / name) == digest, name

    for stem, words in (
        ("learn", firmware.listen()),
        ("left", firmware.answer(0)),
        ("right", firmware.answer(1)),
    ):
        assert len(words) == (204 if stem == "learn" else 279)
        assert (work / "images" / (stem + ".hex")).read_bytes() == "".join(
            f"{w:04x}\n" for w in words
        ).encode("ascii")
    print(
        "PASS  Listener and both responders reassembled. Build 7 input hashes checked."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--capture",
        type=Path,
        help="Also compare with the original sigrok 2xds18b20.sr",
    )
    args = parser.parse_args()
    assert check.sha(ARCHIVE) == DIGEST, "recordings.zip changed"
    trace = prepare.raw()
    assert len(trace) == 404 and sum(low + high for low, high in trace) == 31323
    if args.capture:
        assert prepare.from_capture(args.capture) == trace
        print("PASS  All 404 low/high intervals match the original capture.")
    with TemporaryDirectory() as temp:
        work = Path(temp)
        with ZipFile(ARCHIVE) as archive:
            archive.extractall(work)
        check_inputs(work)
        for tag in RUNS:
            result = check.audit(work, tag)
            inventory = result["inventory"]
            if tag == "real2":
                assert inventory["3"]["branches"] == [(16, 0), (16, 1)]
                assert not inventory["2"]["branches"]
                for mask in ("3", "2", "1", "0"):
                    print("Linux", mask, ", ".join(inventory[mask]["names"]) or "none")
            if tag == "control2":
                assert inventory["3"]["branches"] == [(55, 0), (55, 1)]
            print("PASS ", tag, result["slots"], "requests")
        faults = negative.tests(work)
        assert len(faults) == 5
        print("PASS  Rejected all five altered recordings.")


if __name__ == "__main__":
    main()
