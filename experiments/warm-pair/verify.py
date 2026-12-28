"""Reassemble both sensor programs and check the Linux, wire and routed recordings."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

if not __debug__:
    raise SystemExit("Run without -O so every check is active.")

import audit
import negative

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ARCHIVE = HERE / "recordings.zip"
EXPECTED = "fd27a6e5460ac69bc7fcc8efa05c8242bf02c221e530b5fff174f45c66441182"


def read(path):
    return json.loads(path.read_bytes())


def hashes(path):
    entries = {}
    for line in path.read_text().splitlines():
        digest, name = line.split(None, 1)
        assert name not in entries, name
        entries[name] = digest
    return entries


def verify_sources(work):
    # These lists cover the predictions and the two separately planned follow-ups.
    for name, expected in (
        ("FREEZE.sha256", "268eb7d7bfbc90f67e5f51b0ad3ac6ab9f976594f003032a7dbaf3f0d8cef27a"),
        ("extras.sha256", "a8951a9b3c2cd3de09ab7d629c5156a28740aaa30cfe087fb1c9b98c711e63e0"),
        (
            "current/followup.sha256",
            "720ae90435e931ba844d85f30df5062dece80e1f7c6072800221cba25ee81dd6",
        ),
    ):
        assert audit.digest(HERE / name) == expected, name
        for path, digest in hashes(HERE / name).items():
            assert audit.digest(HERE / path) == digest, path

    original = hashes(work / "original.sha256")
    for name, expected in original.items():
        # These files alone had paths shortened or hashes updated for distribution.
        if Path(name).name not in {"sim.log", "build.json", "complete.json"}:
            assert audit.digest(work / name) == expected, name
    for name, digest in hashes(work / "rtl-traces.sha256").items():
        assert original[name] == digest, name

    build = read(work / "sim/build.json")
    assert build["calibration"] == "wire-ps"
    timing = REPO / "results/build7/census/delay-inputs.json"
    assert audit.digest(timing) == build["helpers"][timing.name]
    assert timing.read_bytes() == (work / "sim" / timing.name).read_bytes()
    kit = read(timing)
    for name, digest in kit["inputs"].items():
        if name != "tt_um_stephen_ebert_flex6.nl.v":
            assert build["inputs"][name] == digest, name
    for view, info in kit["views"].items():
        name = view + ".sdf"
        assert build["inputs"][name] == build["outputs"][name] == info["adapted"], view
    for name in ("wire_delay.py", "wire_guard.vh", "probe.sv", "probe.sdf"):
        assert audit.digest(HERE.parent / "wire-delay" / name) == build["helpers"][name], name
    assert audit.digest(work / "sim/guarded.sv") == build["outputs"]["guarded.sv"]
    for name in ("flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v"):
        assert audit.digest(REPO / "src" / name) == build["inputs"][name], name
    for name in (
        "RM_IHPSG13_1P_512x16_c2_bm_bist.v",
        "RM_IHPSG13_1P_core_behavioral_bm_bist.v",
    ):
        assert audit.digest(REPO / "test/models/ihp" / name) == build["inputs"][name], name
    assert (
        audit.digest(HERE.parent / "hx711_timing/loader_tasks.vh")
        == build["inputs"]["loader_tasks.vh"]
    )
    assert audit.digest(HERE / "bench.sv") == build["inputs"]["bench.sv"]
    for name, digest in hashes(HERE.parent / "build7/qualification-inputs.sha256").items():
        assert audit.digest(REPO / name) == digest, name

    for path in work.rglob("inputs.json"):
        info = read(path)["files"]
        assert info["build.json"] == original["sim/build.json"]
        assert info["bench.sv"] == build["inputs"]["bench.sv"]
        current = path.relative_to(work).parts[0] == "current"
        base = (work / "current") if current else work
        rig = hashes(base / "rig.sha256")
        assert info["firmware.py"] == rig["firmware.py"]
        plan = "followup.sha256" if current else "FREEZE.sha256"
        assert info[plan] == audit.digest((HERE / "current" if current else HERE) / plan)
        run = "run.py" if current else "trial.py"
        assert info[run] == rig[run]
        for side in ("left.hex", "right.hex"):
            assert info[side] == audit.digest(path.parent / side), path
    print("PASS  Plans, original recordings, build inputs and delay file hashes")


def programs(work):
    # The two modules have the same filename, so load them by path.
    import runpy

    assemble = runpy.run_path(str(HERE / "firmware.py"))["answer"]
    mainline = runpy.run_path(str(HERE / "current/firmware.py"))["answer"]

    def compare(folder, name, words, count):
        assert len(words) == count
        image = (folder / "images" / (name + ".hex")).read_bytes()
        assert image == "".join(f"{w:04x}\n" for w in words).encode("ascii"), name

    for name, lane, raw in [
        ("left", 0, 336),
        ("right", 1, 544),
        ("near", 1, 545),
        ("zero", 0, 0),
    ]:
        compare(work, name, assemble(lane, raw), 460)
    for name, lane, temp, volts in [
        ("left", 0, 30, 313),
        ("right", 1, 33, 313),
        ("zero", 0, 0, 313),
        ("nearleft", 0, 30, 314),
        ("nearright", 1, 33, 314),
    ]:
        compare(work / "current", name, mainline(lane, temp, volts), 485)
    for path in (work / "current/runs").iterdir():
        pair = {"near": ("nearleft", "nearright"), "zero": ("zero", "right")}.get(
            path.name, ("left", "right")
        )
        for side, name in zip(("left", "right"), pair):
            assert (path / (side + ".hex")).read_bytes() == (
                work / "current/images" / (name + ".hex")
            ).read_bytes(), path
    print("PASS  All nine firmware images reassembled")


def verify_runs(work):
    # Execute only the review scripts from the checkout. Use scratch paths for all output.
    for name in (
        "audit.py",
        "check_extra.py",
        "current/verify.py",
        "supplemental/EXPECTATIONS.md",
    ):
        shutil.copyfile(HERE / name, work / name)

    def run(name):
        return json.loads(
            subprocess.check_output([sys.executable, "-B", str(work / name)], cwd=work)
        )

    result = run("audit.py")
    assert result == read(work / "audit-final.json")
    assert result["ok"] and result["verified"] == 19
    runs = result["runs"]
    for name in ("old", "new"):
        guest = runs[name]["linux"]
        print(f"Linux {guest['kernel']}  CRC {guest['crc']}  t={guest['t']}")
    assert runs["pair"]["transactions"][-2]["dq"] == runs["zero"]["transactions"][-2]["dq"]
    print("PASS  Same nine bytes, different Alarm Search responses")
    assert sum(runs[k]["slots"] for k in audit.REFERENCE) == 3708
    print(
        "PASS  12 routed replays, 3,708 samples including resets, both output enables checked"
    )

    saved = read(work / "supplemental/results.json")
    run("check_extra.py")
    assert saved == read(work / "supplemental/results.json")
    assert saved["ok"] and saved["totals"]["verified"] == 12
    assert saved["grid"]["pass_different_from_both"] == 2
    print("PASS  12 Linux controls and 406 pairs checked by arithmetic")

    current = run("current/verify.py")
    assert current == read(work / "current/verified.json") and len(current) == 7
    assert sum(case["slots"] for case in current) == 3348
    print("PASS  Mainline DS2438, both connection orders and five controls on RTL")
    failures = negative.tests(work)
    assert len(failures) == 3
    print("PASS  Rejected three altered copies, including a hidden change at one pad")


def main():
    assert sha256(ARCHIVE.read_bytes()).hexdigest() == EXPECTED, "recordings.zip changed"
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        with ZipFile(ARCHIVE) as z:
            z.extractall(work)
        verify_sources(work)
        programs(work)
        verify_runs(work)


if __name__ == "__main__":
    main()
