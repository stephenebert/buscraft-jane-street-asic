"""Guard regression discovery and the consumer's process isolation."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from tools import run_release_regression as suite

ROOT = Path(__file__).resolve().parents[1]


def detached(script):
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(ROOT), str(ROOT / "test")))
    return subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT,
                          env=env, text=True, capture_output=True, timeout=30)


def test_collecting_replay_does_not_import_consumer_or_mutate_reference():
    result = detached("""
import sys
from tools import program_timing
import test_programmable_output as pins
reference = pins.Reference
import test_workflow_comparison_replay
assert 'tools.replay_workflow_export' not in sys.modules
assert pins.Reference is reference
""")
    assert result.returncode == 0, result.stderr


def test_replay_still_refuses_preloaded_model():
    result = detached("""
from tools import program_timing
from test_workflow_comparison_replay import detached_replayers
detached_replayers()
""")
    assert result.returncode != 0
    assert "model/producer was loaded before detached replay" in result.stderr


def test_detached_replay_guards_block_import_and_execution():
    result = detached("""
import importlib
from test_workflow_comparison_replay import detached_replayers
consumer, spi, uart, guards = detached_replayers()
before = guards()
assert all(before[name] for name in ('import_blocker', 'reference_constructor', 'uart_generator'))
assert before['import_attempts'] == before['execution_attempts'] == []
try:
    importlib.import_module('tools.program_timing')
except ImportError as error:
    assert 'detached replay forbids' in str(error)
else:
    raise AssertionError('model import was permitted')
import test_programmable_output as pins
import tools.uart_program as generator
for callback in (pins.Reference, pins.uart_program, generator.uart_program):
    try:
        callback()
    except RuntimeError:
        pass
    else:
        raise AssertionError('forbidden execution was permitted')
assert guards()['import_attempts'] == ['tools.program_timing']
assert guards()['execution_attempts'] == ['Reference', 'uart_program', 'uart_program']
""")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("omitted", [None, "test/flex_timing_pins.py", "tools/hardware_profile.py",
                                   "tools/protocol_program.py"])
def test_actual_detached_inventory_initializes_and_binds_every_dependency(tmp_path, omitted):
    # Use the current entrypoint's copy list, not a hand-maintained test copy.
    from tools.check_workflow_comparison import DETACHED, OMITTED

    for relative in DETACHED:
        if relative == omitted:
            continue
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    assert all(not (tmp_path / relative).exists() for relative in OMITTED)
    script = """
import json,sys
from pathlib import Path
root=Path(sys.argv[1])
sys.path[:0]=[str(root),str(root/'test')]
from test_workflow_comparison_replay import detached_replayers
consumer, spi, uart, guards = detached_replayers()
assert all(guards()[name] for name in ('import_blocker','reference_constructor','uart_generator'))
assert guards()['import_attempts'] == guards()['execution_attempts'] == []
print(json.dumps(sorted(consumer.source_hashes())))
"""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(tmp_path)],
                            cwd=tmp_path, text=True, capture_output=True, timeout=30)
    if omitted:
        assert result.returncode != 0
        assert "ModuleNotFoundError" in result.stderr
    else:
        import json
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == sorted(DETACHED)


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_plan_discovers_new_tracked_tests_and_reports_simulator_exclusion(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    first = write(tmp_path, "test/test_first.py", "def test_first(): pass\n")
    second = write(tmp_path, "test/test_new.py", "def test_new(): pass\n")
    tool = write(tmp_path, "tools/test_tool.py", "def test_tool(): pass\n")
    fpga = write(tmp_path, "fpga/board/test_report.py", "def test_report(): pass\n")
    sim = write(tmp_path, "test/test_pins.py", "import cocotb\n@cocotb.test()\nasync def pins(dut): pass\n")
    write(tmp_path, "test/test_untracked_thermal.py", "def test_thermal(): pass\n")
    subprocess.run(["git", "add", str(first), str(second), str(sim), str(tool), str(fpga)], cwd=tmp_path, check=True)
    rows = suite.plan(tmp_path)
    assert {r["path"] for r in rows} == {"test/test_first.py", "test/test_new.py", "test/test_pins.py",
                                         "tools/test_tool.py", "fpga/board/test_report.py"}
    assert sum(r["kind"] == "pytest" for r in rows) == 4
    excluded, = [r for r in rows if r["kind"] == "simulator"]
    assert "DUT" in excluded["reason"]
    assert len(suite.plan(tmp_path, ["test/test_untracked_thermal.py"])) == 6


def test_source_zip_regression_discovery_explains_checkout_prerequisite(tmp_path):
    write(tmp_path, 'test/test_exported.py', 'def test_exported(): pass\n')
    with pytest.raises(ValueError, match='git clone; source ZIPs'):
        suite.plan(tmp_path)


def test_python_floor_fails_before_imports_or_output_creation():
    result = detached("import sys,runpy; sys.version_info=(3,10,0); "
                      "runpy.run_path('tools/run_release_regression.py', run_name='__main__')")
    assert result.returncode != 0
    assert 'Python 3.11 or newer' in result.stderr
    assert 'Traceback' not in result.stderr


@pytest.mark.parametrize("content", [
    "def helper(): pass\n",
    "import cocotb\n@cocotb.test()\nasync def pins(dut): pass\ndef test_other(): pass\n",
])
def test_unclassified_or_mixed_top_level_module_cannot_disappear(tmp_path, content):
    path = write(tmp_path, "test/test_unknown.py", content)
    with pytest.raises(ValueError):
        suite.classify(path)


@pytest.mark.parametrize("body,expected", [
    ("def test_ok(): assert True\n", "passed"),
    ("def test_bad(): assert False\n", "failed"),
    ("import pytest\ndef test_gap(): pytest.skip('missing fixture')\n", "incomplete"),
    ("import unavailable_dependency\ndef test_gap(): pass\n", "failed"),
])
def test_module_results_cannot_hide_failure_skip_or_missing_dependency(tmp_path, body, expected):
    write(tmp_path, "test/test_case.py", body)
    output = tmp_path / "receipts"
    output.mkdir()
    result = suite.run_module(tmp_path, output, dict(path="test/test_case.py", kind="pytest"), 30)
    assert result["status"] == expected
    if expected == "incomplete":
        assert "missing fixture" in result["skips"][0]["message"]
    if "unavailable_dependency" in body:
        assert result["errors"]


def test_case_counts_are_read_from_junit_without_fixed_expected_total(tmp_path):
    path = tmp_path / "junit.xml"
    path.write_text('<testsuites><testsuite><testcase classname="a" name="first"/>'
                    '<testcase classname="a" name="second"/></testsuite></testsuites>')
    assert suite.pytest_summary(path) == dict(cases=2, passed=2, failures=[], errors=[], skips=[])


@pytest.mark.parametrize("relative", sorted(suite.FIXTURE_CLI))
def test_cli_initialized_cases_are_explicit_fixture_exclusions(tmp_path, relative):
    path = write(tmp_path, relative, "def test_needs_cli_state(): pass\n")
    kind, reason = suite.classify(path, relative)
    assert kind == "fixture_cli"
    assert "CLI" in reason and "--" in reason


@pytest.mark.parametrize("change,expected", [
    ({}, "passed"), ({"skips": 1}, "incomplete"), ({"status": "failed"}, "failed"),
    ({"sources_unchanged": False}, "failed"), ({"compile_returncode": 1}, "failed"),
    ({"skips": None}, "failed"),
])
def test_native_session_receipt_cannot_hide_skips_or_failed_status(tmp_path, change, expected):
    import json
    report = dict(schema="eeprom-portable-c-session-v1", status="passed", tests=2,
                  failures=0, errors=0, skips=0, compile_returncode=0, sources_unchanged=True)
    report.update(change)
    script = ("import json,sys\nfrom pathlib import Path\n"
              "out=Path(sys.argv[2]);out.mkdir()\n"
              f"(out/'report.json').write_text({json.dumps(json.dumps(report))})\n")
    write(tmp_path, "demo/eeprom-pico/test_session.py", script)
    output = tmp_path / "receipts"
    output.mkdir()
    result = suite.run_module(tmp_path, output, dict(path=suite.NATIVE_SESSION, kind="native_session"), 30)
    assert result["status"] == expected
    if expected == "incomplete":
        assert len(result["skips"]) == 1


def test_package_dependency_receipt_binds_report_members_and_notices(tmp_path):
    import json
    image = write(tmp_path, "firmware/test.uf2", "fixture firmware")
    report = write(tmp_path, "report.json", json.dumps({"firmware_sha256": {
        "firmware/test.uf2": suite.file_hash(image)}}))
    receipt = suite.package_input(str(report), ("firmware_sha256",))
    assert receipt["value"] == str(report)
    assert receipt["sha256"] == suite.file_hash(report)
    assert receipt["declared_members"]["firmware/test.uf2"] == dict(
        expected_sha256=suite.file_hash(image), actual_sha256=suite.file_hash(image))
    write(tmp_path, "notices/manifest.json", "{}")
    license = write(tmp_path, "notices/LICENSE", "License fixture")
    assert suite.package_input(str(tmp_path / "notices"))["file_sha256"]["LICENSE"] == suite.file_hash(license)


def test_package_dependency_receipt_does_not_follow_manifest_escape(tmp_path):
    report = write(tmp_path, "report.json", '{"artifact_sha256":{"../outside":"digest"}}')
    result = suite.package_input(str(report), ("artifact_sha256",))
    assert "outside its directory" in result["manifest_error"]
    assert "declared_members" not in result


def committed_tree(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    write(root, "test/test_case.py", "def test_ok(): pass\n")
    write(root, "docs/review.md", "Original review\n")
    subprocess.run(["git", "add", "test", "docs"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Regression fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "Fixture base"], cwd=root, check=True)


def test_existing_dirty_tree_is_identified_but_is_not_a_failure(tmp_path):
    committed_tree(tmp_path)
    write(tmp_path, "docs/review.md", "Existing user edits\n")
    write(tmp_path, "test/test_added.py", "def test_new(): pass\n")
    write(tmp_path, "test/test_unrelated.py", "def test_other(): pass\n")
    before = suite.source_snapshot(tmp_path, ["test/test_added.py"])
    assert "docs/review.md" in before["tracked_status_porcelain"]
    assert before["tracked_file_sha256"]["docs/review.md"] == suite.file_hash(tmp_path / "docs/review.md")
    assert set(before["explicitly_included_file_sha256"]) == {"test/test_added.py"}
    assert "test/test_unrelated.py" not in before["tracked_file_sha256"]
    assert suite.source_changes(before, suite.source_snapshot(tmp_path, ["test/test_added.py"])) == []


def test_new_runner_helper_is_bound_before_its_first_commit(tmp_path):
    committed_tree(tmp_path)
    helper = write(tmp_path, 'tools/reproduction_inputs.py', 'def source_commit(root): return None\n')
    before = suite.source_snapshot(tmp_path)
    assert before['explicitly_included_file_sha256']['tools/reproduction_inputs.py'] == suite.file_hash(helper)
    helper.write_text('changed helper\n')
    assert suite.source_changes(before, suite.source_snapshot(tmp_path)) == ['tools/reproduction_inputs.py']


@pytest.mark.parametrize("relative", ["docs/review.md", "test/test_case.py", "test/test_added.py"])
def test_midrun_change_is_detected_even_if_tree_was_dirty_already(tmp_path, relative):
    committed_tree(tmp_path)
    write(tmp_path, "docs/review.md", "Existing user edits\n")
    write(tmp_path, "test/test_added.py", "def test_new(): pass\n")
    before = suite.source_snapshot(tmp_path, ["test/test_added.py"])
    write(tmp_path, relative, "Changed during tests\n")
    after = suite.source_snapshot(tmp_path, ["test/test_added.py"])
    assert suite.source_changes(before, after) == [relative]
