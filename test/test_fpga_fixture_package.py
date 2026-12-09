"""Reject incomplete or altered fixture archives, including under Python -O."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest


TOOL = Path(__file__).resolve().parents[1] / "tools/package_fpga_fixture.py"
SPEC = importlib.util.spec_from_file_location("fpga_fixture_package", TOOL)
PACKAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PACKAGE)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def contents():
    bitstream = b"fixture bitstream"
    snapshots = {f"source{i}.v": str(i).encode() for i in range(20)}
    sources = {name: sha(data) for name, data in snapshots.items()}
    report = {
        "status": "pass", "simulation_checks": 979, "irq_clear_cycles": [9, 9],
        "audit": {"fmax_mhz": {"achieved": 30, "constraint": 20}},
        "source_sha256": sources,
        "artifact_sha256": {"mcp-effect-ulx3s.bit": sha(bitstream),
                            **{"source/" + name: sha(data)
                               for name, data in snapshots.items()}},
    }
    files = {"fixture/mcp-effect-ulx3s.bit": bitstream,
             "fixture/result.json": json.dumps(report).encode(),
             "tool/package_fpga_fixture.py": TOOL.read_bytes(),
             **{"fixture/source/" + name: data for name, data in snapshots.items()}}
    manifest = {"schema": PACKAGE.SCHEMA, "compatible_source_commit": "1" * 40,
                "qualified_sources": sources,
                "files": {name: sha(data) for name, data in files.items()}}
    files["manifest.json"] = json.dumps(manifest).encode()
    return files


def archive(path, files, extra=None):
    with zipfile.ZipFile(path, "w") as handle:
        for name, data in files.items():
            handle.writestr(name, data)
        if extra:
            handle.writestr(*extra)


def change_report(files, change):
    report = json.loads(files["fixture/result.json"])
    change(report)
    files["fixture/result.json"] = json.dumps(report).encode()
    manifest = json.loads(files["manifest.json"])
    manifest["files"]["fixture/result.json"] = sha(files["fixture/result.json"])
    files["manifest.json"] = json.dumps(manifest).encode()


def test_complete_fixture(tmp_path):
    path = tmp_path / "valid.zip"
    archive(path, contents())
    assert len(PACKAGE.verify(path)["qualified_sources"]) == 20


@pytest.mark.parametrize("missing", [True, False])
def test_source_claim_must_match_snapshot(tmp_path, missing):
    files = contents()
    name = "fixture/source/source0.v"
    if missing:
        del files[name]
        change_report(files, lambda r: r["artifact_sha256"].pop("source/source0.v"))
    else:
        files[name] = b"different source"
        change_report(files, lambda r: r["artifact_sha256"].update(
            {"source/source0.v": sha(files[name])}))
    manifest = json.loads(files["manifest.json"])
    manifest["files"] = {n: sha(data) for n, data in files.items() if n != "manifest.json"}
    files["manifest.json"] = json.dumps(manifest).encode()
    path = tmp_path / "inconsistent-source.zip"
    archive(path, files)
    with pytest.raises(ValueError, match="[Ss]ource snapshot"):
        PACKAGE.verify(path)


@pytest.mark.parametrize("optimized", [False, True])
def test_changed_bitstream_cli_fails(tmp_path, optimized):
    files = contents()
    files["fixture/mcp-effect-ulx3s.bit"] += b"changed"
    path = tmp_path / "altered.zip"
    archive(path, files)
    command = [sys.executable] + (["-O"] if optimized else [])
    result = subprocess.run(command + [str(TOOL), "verify", str(path)], capture_output=True)
    assert result.returncode != 0
    assert b"File hash differs" in result.stderr


@pytest.mark.parametrize("change,message", [
    (lambda r: r.update(status="fail"), "did not pass"),
    (lambda r: r.update(simulation_checks=0), "No FPGA simulation checks"),
    (lambda r: r["audit"]["fmax_mhz"].update(achieved=19), "FPGA timing failed"),
    (lambda r: r.update(source_sha256={}), "source inventory differs"),
])
def test_changed_result_rejected(tmp_path, change, message):
    files = contents()
    change_report(files, change)
    path = tmp_path / "invalid-result.zip"
    archive(path, files)
    with pytest.raises(ValueError, match=message):
        PACKAGE.verify(path)


@pytest.mark.parametrize("kind", ["missing", "duplicate", "traversal", "symlink"])
def test_invalid_archive_inventory(tmp_path, kind):
    files = contents()
    extra = None
    if kind == "missing":
        del files["fixture/mcp-effect-ulx3s.bit"]
    elif kind == "duplicate":
        extra = ("manifest.json", files["manifest.json"])
    elif kind == "traversal":
        extra = ("../escape", b"no")
    else:
        info = zipfile.ZipInfo("link")
        info.external_attr = 0o120777 << 16
        extra = (info, b"fixture/result.json")
    path = tmp_path / "invalid-inventory.zip"
    archive(path, files, extra)
    with pytest.raises(ValueError):
        PACKAGE.verify(path)
