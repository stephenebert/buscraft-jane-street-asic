# SPDX-License-Identifier: Apache-2.0
"""Validate the local commitments, redacted diagnostics and raw observations."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from deadline import ROOT, REPO, READERS

if not __debug__:
    raise SystemExit("Run without -O. Validation uses assertions.")

FREEZE = {
    "freeze.json": "bfd5d5e109b19b9780a5590b1ae6de603691409a9b3486372b90856ce82f5c12",
    "spi_control/freeze.json": "70f2043b2e9add4a4a04f2ba30d5068231533ae78a519620fe80bba491d2256b",
    "spi_units/freeze.json": "8b28c8109a971cafffc77185b6c690b81fa124f1e9b5836ddbe7acf2649434ec",
}
SENSITIVITY = "347ca1db0c51bd01498bbf62477ff356e2e57a7a52d790e35b24145ed77d1f64"
ARCHIVE = "7cc344cd8b9dfa1dc3d1e19cea46595adc161967fc0f13578a25e08a8677813f"
CONTROLS = ("rtl", "gates")
SPI = ("spi_control", "spi_units")

# The original workspace had local copies of these unchanged inputs.
SHARED = {
    **{f"cases/e{i}.hex": READERS / f"e{i}.hex" for i in range(4)},
    **{
        f"cases/three.{ext}": ROOT.parent / f"four-readers/three.{ext}"
        for ext in ("sv", "py", "txt")
    },
    **{
        f"core/tools/{n}.py": REPO / f"tools/{n}.py"
        for n in ("hardware_profile", "protocol_program")
    },
    "core/analyze.py": ROOT.parent / "build7/certificates/analyze.py",
    "core/LICENSE": REPO / "LICENSE",
    "bench/loader_tasks.vh": ROOT.parent / "hx711_timing/loader_tasks.vh",
}
# Local build scripts, prose and machine-specific executables are hash-only.
OMITTED = {
    "build.py",
    "experiment.py",
    "routes/README.md",
    "routes/extract.py",
    "spi/README.md",
    *(f"{pair}/build_control.py" for pair in SPI),
    *(f"{pair}/paired.vvp" for pair in SPI),
    *(f"models/{job}.{ext}" for job in ("timed", "gates", "rtl") for ext in ("vvp", "log")),
}


def digest(raw):
    return sha256(raw).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


class Receipts:
    """Never import modules from, or extract, the recording archive."""

    def __init__(self):
        raw = (ROOT / "records.zip").read_bytes()
        assert digest(raw) == ARCHIVE, "recording archive changed"
        with ZipFile(BytesIO(raw)) as z:
            self.files = {key: z.read(key) for key in z.namelist()}
        self.paths = self.get("redactions.json")
        assert set(self.paths) == {k for k, v in self.files.items() if b"$WORK" in v}
        for key, row in self.paths.items():
            assert digest(self.files[key]) == row["shared"], key
        self.locks = {}
        for key, expected in FREEZE.items():
            raw = (ROOT / key).read_bytes()
            assert digest(raw) == expected, key
            lock = json.loads(raw)
            for path, checksum in lock["files"].items():
                if path not in OMITTED:
                    assert self.frozen_digest(path) == checksum, path
            self.locks[key] = lock
        assert self.get("freeze.json")["jobs"] == ["slow", "typ", "fast", "rtl", "gates"]
        plan = self.get("sensitivity/plan.json")
        assert digest(self.files["sensitivity/plan.json"]) == SENSITIVITY
        assert plan["forecast"] == FREEZE["freeze.json"]
        assert digest(self.files["frozen/aperture.py"]) == plan["tool"]
        self.check_sources()

    def get(self, name):
        if name in FREEZE:
            return self.locks[name]
        return json.loads(self.files[name])

    def original_digest(self, key):
        # Raw pin data is never redacted. Jobs and logs record both hashes.
        if key in self.paths:
            return self.paths[key]["original"]
        return digest(self.files[key])

    def frozen_digest(self, key):
        if key in SHARED:
            return digest(SHARED[key].read_bytes())
        if key == "core/tools/__init__.py":
            return digest(b"")
        if key in ("spi_units/predictions.json", "spi_units/commands.txt"):
            key = key.replace("spi_units/", "spi_control/")
        if "frozen/" + key in self.files:
            return self.original_digest("frozen/" + key)
        if key in self.files:
            return self.original_digest(key)
        return digest((ROOT / key).read_bytes())

    def check_sources(self):
        inputs = self.get("source.json")["inputs"]
        model = {Path(k).name: h for k, h in inputs.items()}
        for k, h in inputs.items():
            if "/src/" in k:
                assert digest((REPO / "src" / Path(k).name).read_bytes()) == h, k
        registered = load(REPO / "results/build7/census/delay-inputs.json")
        sha = load(ROOT / "routes/routes.json")["sha256"]
        assert digest((ROOT / "routes/screen.sdc").read_bytes()) == sha["screen.sdc"]
        for name, h in registered["inputs"].items():
            assert model[name] == h, name
            if name.endswith(".nl.v"):
                assert sha["final/nl/" + name] == h
        for name, view in registered["views"].items():
            f = name + ".sdf"
            assert sha[f] == model[f] == view["adapted"]
            assert view["skipped_sections"] == 3044 and len(view["omitted_macro_checks"]) == 5
        for name, h in model.items():
            if name.startswith("RM_"):
                assert digest((REPO / "test/models/ihp" / name).read_bytes()) == h, name
        for pair in SPI:
            for k, h in self.get(pair + "/freeze.json")["external"].items():
                if k.endswith("/timing.sv"):
                    assert (
                        digest((ROOT.parent / "spi-replies/pilot/timing.sv").read_bytes()) == h
                    ), k
                if "/models/" in k and "/wirecheck/" not in k:
                    assert model[Path(k).name] == h, k

    def job(self, view, pair=None):
        """Check run chronology, the exact input and each simulator diagnostic."""
        prefix = pair + "/" if pair else ""
        folder = f"{prefix}runs/{view}/"
        seal = prefix + "freeze.json"
        job = self.get(folder + "job.json")
        done = self.get(folder + ("receipt.json" if pair else "result.json"))
        assert job["seal"] == FREEZE[seal]
        assert self.get(seal)["utc"] < job["utc"] < done["utc"] and done["code"] == 0
        checks = done["files"]
        traces = ("base.pins", "pilot.pins") if pair else ("edges.txt",)
        expected = {"job.json", "run.log", *traces}
        if not pair:
            assert job["view"] == view
            expected.update(("input.txt", "jtag.hex", "microwire.hex"))
            stimulus = "slow" if view in CONTROLS else view
            assert checks["input.txt"] == digest(self.files[f"predictions/{stimulus}.txt"])
            for name in ("jtag.hex", "microwire.hex"):
                assert checks[name] == self.frozen_digest("fresh/targets/" + name)
        assert set(checks) == expected
        for f in ("job.json", "run.log", *traces):
            assert self.original_digest(folder + f) == checks[f], f
        for t in traces:
            assert folder + t not in self.paths
        args = job["argv" if pair else "args"]
        timed = view not in CONTROLS
        assert len(args) == 2 + timed and Path(args[0]).name == "vvp"
        assert Path(args[1]).stem == ("paired" if pair else "timed" if timed else view)
        lines = self.files[folder + "run.log"].decode().splitlines()
        if timed:
            assert args[2].startswith("+SDF=")
            sdf = args[2][5:]
            assert ("/wirecheck/" in sdf) == (pair == "spi_units")
            filename = Path(sdf).name
            sources = self.get(seal)["external"] if pair else self.get("source.json")["inputs"]
            assert filename.startswith("nom_" + view) and filename.endswith(".sdf")
            assert any(sdf.endswith("/" + key) for key in sources)
            assert len(set(lines[:3044])) == 3044
            for line in lines[:3044]:
                assert line.startswith(f"SDF WARNING: {sdf}:") and line.endswith(
                    "TIMINGCHECK not supported."
                )
            lines = lines[3044:]
        assert "$finish called" in lines[-1]
        if pair:
            assert lines[:-1] == ["Done 16 frames 86 words", "Done 16 frames 95 words"]
        else:
            assert (
                len(lines) == 10 and lines[-2] == "PASS all cases, readback, ownership and status"
            )
            for k in range(4):
                assert lines[2 * k].startswith(
                    f"case {k} kind {k // 2} engine {3 * (k % 2)} start "
                )
                assert (
                    int(lines[2 * k].split()[-1]) % 20000 == 0
                    and lines[2 * k + 1] == f"case {k} complete"
                )
        return tuple(self.files[folder + name] for name in traces)
