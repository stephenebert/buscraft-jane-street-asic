"""Validate 23 saved mainline boots with the adapted DHT11 checker."""
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import Path as ZipPath, ZipFile

from prepare import BASE, HERE, ROOT, prepare

PACK = "3e1597c3fd97fa686158ae881a5f3882ff07c72ffc4fa97039494d557fbcd70b"
STOCK = "a956748644901c616bae5697b118104a2f0297eaff00f1868fbc95bfff80fdae"
COMPARISON = "11a01bcb94a6e642bea7b18203d96668df2bcfebf25a2e5bc6325fe682a3c2b7"


def build_inputs(check, files, staged):
    build = (files / "build.log").read_text()
    assert "linux.tar: OK" in build and "7.4.0\n" in build
    assert f"{STOCK}  drivers/iio/humidity/dht11.c" in build
    assert "/tmp/board-comparison/dht11.c: OK" in build
    assert check.digest(files / "out/.config") + "  /tmp/obj/.config" in build
    identities = check.manifest(files / "run-inputs.sha256")
    for name, digest in identities.items():
        assert digest == check.digest(staged / name), name
    stock, changed = [check.manifest(files / f"out/{mode}.sha256")
                      for mode in ("stock", "comparison")]
    assert stock["/tmp/board-stock/dht11.c"] == STOCK
    assert changed["/tmp/board-comparison/dht11.c"] == COMPARISON
    assert stock["init"] == check.digest(staged / "linux/init")
    for key in ("init", "link_gpio.ko", "guest", "/out/Image"):
        assert stock[key] == changed[key]
    assert stock["dht11.ko"] != changed["dht11.ko"]
    assert stock["/out/Image"] + "  /tmp/obj/arch/arm64/boot/Image" in build
    compiled = dict(line.split() for line in (files / "compile.log").read_text().splitlines())
    return {
        "out/Image": stock["/out/Image"],
        "out/stock.gz": stock["/out/stock.gz"],
        "out/comparison.gz": changed["/out/comparison.gz"],
        "chip/build/rtl.vvp": compiled["rtl"],
        "chip/build/gates.vvp": compiled["gates"],
        "fast/obj_dir/fast_sim": compiled["verilator"],
        **identities,
    }


def audit(staged, files):
    os.environ["BUSCRAFT_REPO"] = str(ROOT)
    sys.path.insert(0, str(staged))
    import verify as check
    assert check.HERE == staged
    inputs = build_inputs(check, files, staged)
    controls = {**inputs, **{k[8:]: v for k, v in inputs.items() if k.startswith("control/")}}
    boots = files / "boot"
    normal = {f"{model}-{case}" for model in ("full-rtl", "rtl") for case in check.cases}
    normal.add("gates-primary")
    extra = {"full-rtl-" + name for name in check.extra}
    assert {p.name for p in boots.iterdir() if p.is_dir()} == normal | extra
    results = {}
    for name in sorted(normal | extra):
        results[name] = check.check(boots / name, controls if name in extra else inputs)
        args = json.loads((boots / name / "meta.json").read_text())["qemu"]
        assert args[args.index("--network") + 1] == "none"
        assert args[args.index("--platform") + 1] == "linux/arm64"
        assert args[args.index("--pull") + 1] == "never"
        assert "sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02" in args

    def edges(name):
        return [row["edges_ns"] for row in check.lines(boots / name / "chip/commands.jsonl")
                if row["kind"] == "request"]

    previous = BASE / "results.csv"
    assert check.digest(previous) == "bd38360c2f053d6723969d9ba9bb667ace4da694ef7e16ad7f543badbe084fc2"
    prior = {row["id"]: row for row in csv.DictReader(previous.read_text().splitlines())}
    assert set(prior) == normal
    for name in normal:
        for field in ("case", "engine", "driver", "reads_mC", "frames", "starts_after_reads",
                      "retry_host_pulses", "idle_elision_ns", "observer_sha256", "target_sha256"):
            assert str(results[name][field]) == prior[name][field], (name, field)
    assert len({r["observer_sha256"] for r in results.values()}) == 1
    for name in check.cases:
        a, b = "full-rtl-" + name, "rtl-" + name
        assert results[a]["target_sha256"] == results[b]["target_sha256"]
        assert edges(a) == edges(b)
    assert edges("gates-primary") == edges("full-rtl-primary")
    assert results["gates-primary"]["target_sha256"] == results["full-rtl-primary"]["target_sha256"]
    for suffix in ("17", "31"):
        a, b = "full-rtl-stock" + suffix, "full-rtl-comparison" + suffix
        assert results[a]["target_sha256"] == results[b]["target_sha256"]
        assert edges("full-rtl-cached" + suffix) == edges(a) == edges(b)[:2]
        assert edges(b)[2] == edges("full-rtl-comparison")[1]
    rows = list(results.values())
    table = StringIO()
    writer = csv.DictWriter(table, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    assert table.getvalue() == (HERE / "results.csv").read_text()
    for group, names in (("original cases", normal), ("three-frame controls", extra)):
        reads = sum(len(results[n]["reads_mC"].split()) for n in names)
        starts = sum(len(results[n]["frames"].split()) for n in names)
        print(f"PASS  {group}, {len(names)} boots, {reads} reads, {starts} wire transactions")
    print("PASS  Original firmware, frames, readings and requests match Linux 7.3.8")
    print("PASS  Both RTL models, 84 fresh-boot gate edges and paired 17 / 31 C controls")
    print("PASS  Reassembled programs, checked every recorded pin change and reproduced results.csv")
    print("Largest interval difference in ns", max(row["max_interval_difference_ns"] for row in rows))


def main():
    path = HERE / "recordings.zip"
    assert sha256(path.read_bytes()).hexdigest() == PACK
    with TemporaryDirectory() as tmp, ZipFile(path) as z:
        stage = Path(tmp).resolve() / "check"
        prepare(stage)
        audit(stage, ZipPath(z))
        # Reuse the two original mutation tests on the new comparison boot.
        (stage / "recordings.zip").write_bytes(path.read_bytes())
        sys.stdout.flush()
        subprocess.run([sys.executable, "-B", "negative.py"], cwd=stage, check=True)


if __name__ == "__main__":
    main()
