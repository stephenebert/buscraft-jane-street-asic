"""Recreate the DHT11 alignment study in a new scratch directory."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("BUSCRAFT_REPO", HERE.parents[2])).resolve()
BASE = ROOT / "experiments/mainline-sensors/dht"
GROUPS = ("run", "run/control", "edge", "trace", "pulse48980", "pulse49020")


def patch(folder, data):
    subprocess.run(
        ["git", "apply", "--no-index", "--whitespace=nowarn", "-"],
        cwd=folder,
        input=data,
        check=True,
    )


def prepare(work, stock):
    """Start with the earlier study's two-frame and three-frame runners."""
    run = work / "run"
    control = run / "control"
    linux = run / "linux"
    runpy.run_path(str(BASE / "prepare.py"))["prepare"](run)
    patch(run, (HERE / "guest.diff").read_bytes())
    shutil.copyfile(linux / "guest.c", control / "linux/guest.c")
    compile_all = (run / "compile.py").read_text()
    (run / "compile-verilator.py").write_text(
        compile_all.replace('("rtl", "gates", "verilator")', '("verilator",)')
    )

    # Match the container build. Keep the filename dht11.c through both patches.
    source = linux / "dht11.c"
    source.write_bytes(stock)
    stamp = (linux / "comparison.diff").read_bytes()
    patch(linux, stamp.replace(b"linux/compare.c", b"linux/dht11.c"))
    assert sha256(source.read_bytes()).hexdigest() == (
        "11a01bcb94a6e642bea7b18203d96668df2bcfebf25a2e5bc6325fe682a3c2b7"
    )
    shutil.copyfile(HERE / "guard.diff", linux / "guard.diff")
    patch(linux, (linux / "guard.diff").read_bytes())
    source.rename(linux / "guard.c")
    source.write_bytes(stock)

    def copy_runner(dest):
        shutil.copytree(linux, dest / "linux")
        shutil.copytree(run / "chip", dest / "chip")
        (dest / "fast").mkdir()
        for name in ("run.py", "fast/livechip.py", "fast/compile.sh"):
            shutil.copyfile(run / name, dest / name)

    edge = work / "edge"
    copy_runner(edge)
    for name in ("launch.sh", "COMMIT", "tar.sha"):
        shutil.copyfile(run / name, edge / name)
    patch(edge, (HERE / "edge.diff").read_bytes())
    shutil.copyfile(linux / "guard.c", edge / "linux/trace.c")
    patch(edge, (HERE / "trace.diff").read_bytes())

    # The two expired-cache traces need the third programmed reply.
    trace = work / "trace"
    shutil.copytree(edge / "linux", trace / "linux")
    for folder in ("chip", "fast"):
        shutil.copytree(control / folder, trace / folder)
    (trace / "run.py").write_text(
        (edge / "run.py").read_text().replace("second=b,", "second=b,\n        third=again,")
    )

    for width in (48980, 49020):
        dest = work / f"pulse{width}"
        copy_runner(dest)
        # Shorten only the first reply and update the two wire checks to match.
        for name, before, after in (
            ("firmware.py", "hold(0, 4000)", f"hold(0, {width // 20} if name=='first' else 4000)"),
            ("livechip.py", "[80000,80000]", f"[80000, {width} if not self.starts else 80000]"),
            ("audit.py", "110010, 190010]", f"110010, {110010 + width} if not starts else 190010]"),
        ):
            path = dest / "chip" / name
            path.write_text(path.read_text().replace(before, after))


def check_inputs(work):
    """Check the generated sources, original plans and both program images per boot."""
    with ZipFile(HERE.parent / "recordings.zip") as saved:
        verify = runpy.run_path(str(HERE.parent / "verify.py"))
        hashes = verify["verify_files"](saved)
        for group in GROUPS:
            name = group + "/cases.json"
            (work / name).write_bytes(saved.read(name))
    sources = [path for path in work.rglob("*") if path.is_file()]
    for path in sources:
        name = path.relative_to(work).as_posix()
        assert sha256(path.read_bytes()).hexdigest() == hashes[name], name

    count = 0
    for group in GROUPS:
        folder = work / group
        firmware = runpy.run_path(str(folder / "chip/firmware.py"))
        triple = runpy.run_path(str(folder / "chip/triple.py"))
        cases = json.loads((folder / "cases.json").read_bytes())
        for name, case in cases.items():
            first, second, *third = map(bytes.fromhex, case["frames"])
            if group in ("run/control", "trace"):
                assert third == [triple["THIRD"]]
                target = triple["target"](first, second)
            else:
                assert not third
                target = firmware["target"](first, second)
            for label, words in [("target", target), ("observer", firmware["observer"]())]:
                path = f"{group}/boot/full-rtl-{name}/chip/{label}.hex"
                data = "".join(f"{word:04x}\n" for word in words).encode()
                assert sha256(data).hexdigest() == hashes[path], path
            count += 1
        print(group, len(cases), "boots", flush=True)
    assert count == 147
    print(f"Matched {len(sources)} input files and {2 * count} firmware images.", flush=True)


def check_boot(boot, case, audit):
    result = json.loads((boot / "result.json").read_bytes())
    reads = result["reads"]
    assert all(r["err"] in (0, 5) for r in reads), boot
    values = ["EIO" if r["err"] else r["value"] for r in reads]
    assert values == case["expected"], boot
    assert [r["starts"] for r in reads] == case["starts"], boot
    assert audit(boot / "chip")["starts"] == result["watcher_starts"] == case["starts"][-1], boot
    print("PASS", boot.name, values, case["starts"], flush=True)


def simulate(work, selected):
    run = work / "run"
    edge = work / "edge"
    python = [sys.executable, "-B"]
    groups = {}
    for group in GROUPS:
        folder = work / group
        cases = json.loads((folder / "cases.json").read_bytes())
        for name, case in cases.items():
            if not selected or name in selected:
                groups.setdefault(folder, {})[name] = case
    unknown = set(selected) - {name for cases in groups.values() for name in cases}
    if unknown:
        raise SystemExit("Unknown case(s): " + ", ".join(sorted(unknown)))

    subprocess.run([*python, "compile-verilator.py"], cwd=run, check=True)
    built = set()
    for folder, cases in groups.items():
        source = edge if folder.name in ("edge", "trace") else run
        if source not in built:
            with (source / "build.log").open("w") as log:
                subprocess.run(
                    ["sh", "launch.sh"],
                    cwd=source,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                )
            built.add(source)
        if folder != run:
            for name in ("chip/build", "fast/obj_dir"):
                (folder / name).symlink_to(run / name, target_is_directory=True)
        if folder != source:
            shutil.copytree(source / "out", folder / "out")
        audit = runpy.run_path(str(folder / "chip/audit.py"))["verify"]
        for name, case in cases.items():
            subprocess.run([*python, "run.py", name, "verilator"], cwd=folder, check=True)
            check_boot(folder / "boot" / ("full-rtl-" + name), case, audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="new scratch directory")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--case", action="append", default=[], help="run this case (repeatable)")
    options.add_argument(
        "--prepare-only",
        type=Path,
        metavar="DHT11_C",
        help="use this stock driver and stop before compilation",
    )
    args = parser.parse_args()
    if not __debug__ or sys.version_info < (3, 9):
        parser.error("Use Python 3.9 or later without -O.")
    os.environ["BUSCRAFT_REPO"] = str(ROOT)
    sys.path.insert(0, str(ROOT))
    if args.prepare_only:
        stock = args.prepare_only.read_bytes()
    else:
        for key in ("LINUX_TAR", "B7_PHYSICAL"):
            if not os.environ.get(key) or not Path(os.environ[key]).is_absolute():
                parser.error(f"Set {key} to an absolute path.")
        archive = Path(os.environ["LINUX_TAR"])
        with archive.open("rb") as stream:
            commit = subprocess.check_output(["git", "get-tar-commit-id"], stdin=stream)
        assert commit.strip() == (BASE / "COMMIT").read_bytes().strip(), "wrong Linux commit"
        stock = subprocess.check_output(["tar", "-xOf", archive, "drivers/iio/humidity/dht11.c"])
    work = args.dest.resolve()
    work.mkdir(mode=0o700)
    prepare(work, stock)
    check_inputs(work)
    if not args.prepare_only:
        simulate(work, args.case)


if __name__ == "__main__":
    main()
