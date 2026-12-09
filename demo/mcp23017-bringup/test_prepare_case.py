"""Offline packaging checks against genuine build artifacts, never synthetic UF2.

Set MCP_PACKAGE_NOTICES to a fresh complete package_notices.py output that binds
the current cases/wiring and the same firmware. Optional MCP_PACKAGE_BUILD_REPORT
and MCP_PACKAGE_FPGA_RESULT select other passed builds. Use a fresh pytest
--basetemp under build/ to preserve every successful and refused package.
"""
import importlib.util
import json
import os
from pathlib import Path
import shutil

import pytest
from tools.retained_source_versions import RETAINED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("mcp_case_packager", HERE / "prepare_case.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


@pytest.fixture(scope="session")
def evidence():
    notice = os.environ.get("MCP_PACKAGE_NOTICES")
    if not notice:
        pytest.skip("Set MCP_PACKAGE_NOTICES to actual freshly repackaged build notices")
    build = Path(os.environ.get("MCP_PACKAGE_BUILD_REPORT", ROOT / "build/mcp23017-pico-build-02/report.json")).resolve()
    fpga = Path(os.environ.get("MCP_PACKAGE_FPGA_RESULT", ROOT / "build/ulx3s-mcp-build-02/result.json")).resolve()
    notice = Path(notice).resolve()
    assert build.is_file() and fpga.is_file() and (notice / "manifest.json").is_file()
    return build, fpga, notice


@pytest.fixture(autouse=True)
def recorded_source_checkout(evidence, tmp_path, monkeypatch):
    """Package the recorded binaries with their exact sources, not newer tools."""
    destination = tmp_path / 'recorded-source'
    sources = read(evidence[0])['source_sha256'] | read(evidence[1])['source_sha256']
    for name, expected in sources.items():
        source = ROOT / name
        if pack.sha(source) != expected:
            assert name in RETAINED and RETAINED[name][1] == expected, name
            source = ROOT / RETAINED[name][0]
        assert pack.sha(source) == expected, name
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    monkeypatch.setattr(pack, 'ROOT', destination)
    return destination


def run(evidence, output, **kwargs):
    build, fpga, notices = evidence
    return pack.package_case(build, fpga, kwargs.pop("case_id", "old_clear"), output,
                             notices=notices, **kwargs)


def rejected(evidence, output, message, **kwargs):
    with pytest.raises((ValueError, FileNotFoundError), match=message):
        run(evidence, output, **kwargs)
    failure = read(output / "manifest.json")
    assert failure["status"] == "error"
    assert failure["package_hashes_verified"] is False
    assert failure["device_accessed"] is False
    assert failure["device_programmed"] is False
    assert failure["error"]


def copy_build(evidence, tmp_path):
    """Copy only relevant original artifacts; never hard-link a mutation fixture."""
    build, fpga, notices = evidence
    target = tmp_path / "private-build"
    target.mkdir()
    shutil.copy2(build, target / "report.json")
    names = list(read(build)["firmware_sha256"])
    names.append("firmware/generated/mcp23017_program.h")
    for name in names:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(build.parent / name, dest)
    return target / "report.json", fpga, notices


def copy_notices(evidence, tmp_path):
    build, fpga, notices = evidence
    target = tmp_path / "private-notices"
    shutil.copytree(notices, target)
    return build, fpga, target


@pytest.mark.parametrize("case_id", list(read(HERE / "cases.json")["cases"]))
def test_declared_case_real_images_notices_and_unfilled_receipt(evidence, tmp_path, case_id):
    out = tmp_path / case_id
    manifest = run(evidence, out, case_id=case_id)
    assert manifest["status"] == "complete" and manifest["package_hashes_verified"] is True
    assert not manifest["device_accessed"] and not manifest["device_programmed"]
    assert not manifest["physical_acceptance_verified"]
    assert set(manifest["images"]) == {"host", "controller", "recorder", "calibration", "fpga"}
    for name, digest in manifest["files"].items():
        assert pack.sha(out / name) == digest
    original = read(evidence[0])["firmware_sha256"]
    case = read(HERE / "cases.json")["cases"][case_id]
    for role in ("host", "controller"):
        image = manifest["images"][role]
        assert image["target"] == case[role + "_target"]
        assert image["sha256"] == original["firmware/" + image["target"] + ".uf2"]
    assert manifest["images"]["calibration"]["path"].startswith("CALIBRATION/")
    notice = read(evidence[2] / "manifest.json")
    assert set(p.name for p in (out / "notices").iterdir()) == set(notice["files"]) | {"manifest.json"}
    assert len(list((out / "notices").glob("LINUX-upstream__*"))) == 5
    assert (out / "notices/LINUX-LICENSE.GPL-2.0").read_bytes() == (evidence[2] / "LINUX-LICENSE.GPL-2.0").read_bytes()
    receipt = read(out / "flash-receipt-template.json")
    assert receipt["verified"] is False and receipt["actual_flash_performed"] is None
    assert receipt["calibration_gp28_isolated"] is None and receipt["trial_wiring_restored"] is None
    for image in receipt["images"].values():
        assert image["actual_board_identity"] is None and image["flash_observation"] is None
    assert "GP28" in (out / "README.txt").read_text()
    assert "Never connect the push-pull" in (out / "README.txt").read_text()


@pytest.mark.parametrize("name", ["mcp_host_clear.uf2", "mcp_controller_fixed_no_event.elf", "mcp_recorder.elf.map"])
def test_altered_real_firmware_selected_or_unselected_rejected(evidence, tmp_path, name):
    private = copy_build(evidence, tmp_path)
    path = private[0].parent / "firmware" / name
    original = path.read_bytes()
    path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
    rejected(private, tmp_path / "refused", "Input digest mismatch")


def test_altered_real_fpga_image_rejected(evidence, tmp_path):
    build, fpga, notices = evidence
    target = tmp_path / "private-fpga"
    target.mkdir()
    report = read(fpga)
    shutil.copy2(fpga, target / "result.json")
    for name in report["artifact_sha256"]:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fpga.parent / name, dest)
    bit = target / "mcp-effect-ulx3s.bit"
    raw = bit.read_bytes()
    bit.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    rejected((build, target / "result.json", notices), tmp_path / "refused", "Input digest mismatch")


@pytest.mark.parametrize("full_source", [False, True], ids=["license", "complete-upstream-source"])
def test_missing_notice_even_if_removed_from_inventory_rejected(evidence, tmp_path, full_source):
    private = copy_notices(evidence, tmp_path)
    manifest_path = private[2] / "manifest.json"
    notice = read(manifest_path)
    name = next(n for n in notice["files"] if n.startswith("LINUX-upstream__")) if full_source else "LINUX-LICENSE.GPL-2.0"
    (private[2] / name).unlink()
    del notice["files"][name]
    write(manifest_path, notice)
    rejected(private, tmp_path / "refused", "Required notice/source file missing|Immutable original notice/source differs|Missing/full upstream source mismatch")


def test_notice_selected_binary_identity_mismatch_rejected(evidence, tmp_path):
    private = copy_notices(evidence, tmp_path)
    manifest_path = private[2] / "manifest.json"
    notice = read(manifest_path)
    notice["firmware"]["mcp_host_clear.uf2"] = notice["firmware"]["mcp_host_preserve.uf2"]
    write(manifest_path, notice)
    rejected(private, tmp_path / "refused", "Notice firmware identities differ")


def test_self_consistent_override_linux_substitution_rejected(evidence, tmp_path):
    private = copy_notices(evidence, tmp_path)
    linux_path = private[2] / "LINUX-manifest.json"
    linux = read(linux_path)
    source = linux["sources"]["before_driver"]
    name = "LINUX-" + source["filename"].replace("/", "__")
    path = private[2] / name
    path.write_bytes(path.read_bytes() + b"\n/* private substitution */\n")
    source["sha256"] = pack.sha(path)
    write(linux_path, linux)
    manifest_path = private[2] / "manifest.json"
    notice = read(manifest_path)
    notice["files"][name]["sha256"] = pack.sha(path)
    notice["files"]["LINUX-manifest.json"]["sha256"] = pack.sha(linux_path)
    write(manifest_path, notice)
    rejected(private, tmp_path / "refused", "Immutable original notice/source differs")


@pytest.mark.parametrize("which", ["pico", "fpga"])
def test_source_inventory_cannot_omit_current_source_check(evidence, tmp_path, which):
    if which == "pico":
        private = copy_build(evidence, tmp_path)
        path = private[0]
        source = "demo/mcp23017-bringup/host.c"
    else:
        build, fpga, notices = evidence
        target = tmp_path / "private-fpga"
        target.mkdir()
        report = read(fpga)
        for name in report["artifact_sha256"]:
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fpga.parent / name, dest)
        path = target / "result.json"
        shutil.copy2(fpga, path)
        private = build, path, notices
        source = "fpga/ulx3s-mcp/ulx3s_mcp_io.v"
    report = read(path)
    del report["source_sha256"][source]
    write(path, report)
    rejected(private, tmp_path / "refused", "source inventory differs from reviewed inputs")


@pytest.mark.parametrize("role", ["host", "controller"])
def test_misassigned_case_rejected_against_compiled_options(evidence, tmp_path, monkeypatch, role):
    canonical = tmp_path / "private-declaration"
    canonical.mkdir()
    for name in ("cases.json", "wiring.json", "CMakeLists.txt"):
        shutil.copy2(HERE / name, canonical / name)
    cases = read(canonical / "cases.json")
    cases["cases"]["old_clear"][role + "_target"] = "mcp_host_preserve" if role == "host" else "mcp_controller_fixed"
    write(canonical / "cases.json", cases)
    # Treat the private altered case file as canonical to exercise the actual
    # compiled-options check, without changing any live declaration.
    monkeypatch.setattr(pack, "HERE", canonical)
    rejected(evidence, tmp_path / "refused", "Case assigned to wrong " + role + " image",
             case_manifest=canonical / "cases.json", wiring=canonical / "wiring.json")


def test_current_firmware_source_drift_rejected(evidence, tmp_path, monkeypatch):
    source = tmp_path / "private-source"
    sources = read(evidence[0])["source_sha256"] | read(evidence[1])["source_sha256"]
    for name in sources:
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pack.ROOT / name, dest)
    host = source / "demo/mcp23017-bringup/host.c"
    host.write_bytes(host.read_bytes() + b"\n/* deliberate private test change */\n")
    monkeypatch.setattr(pack, "ROOT", source)
    rejected(evidence, tmp_path / "refused", "Input digest mismatch")


def test_current_assembler_cannot_be_substituted_for_recorded_build(evidence, tmp_path):
    shutil.copy2(ROOT / 'tools/protocol_program.py', pack.ROOT / 'tools/protocol_program.py')
    rejected(evidence, tmp_path / 'refused', 'Input digest mismatch')


def test_unknown_case_rejected(evidence, tmp_path):
    rejected(evidence, tmp_path / "refused", "Unknown case ID", case_id="not_declared")


def test_overwrite_rejected_without_modifying_existing_output(evidence, tmp_path):
    out = tmp_path / "existing"
    out.mkdir()
    sentinel = out / "manifest.json"
    sentinel.write_bytes(b"existing operator evidence\n")
    before = sentinel.read_bytes(), sentinel.stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        run(evidence, out)
    assert (sentinel.read_bytes(), sentinel.stat().st_mtime_ns) == before
    assert list(out.iterdir()) == [sentinel]
