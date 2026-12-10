#!/usr/bin/env python3
"""Build a small, measured SPI contribution demo in a new output directory."""

import argparse
from copy import deepcopy
import hashlib
from html import escape
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.check_gate_timing import check_evidence
from tools.check_program_timing import digest, source_hashes, validate_bundle, write_json

SCENES = (
    ("original_hold5", "Original program", "satisfied", "spi_original_hold5"),
    ("reordered_hold1", "Reordered program", "satisfied", "spi_reordered_hold5"),
    ("reordered_hold5", "Reordered program", "counterexample", "spi_reordered_hold5"),
)
UNIT_NS = 3.125


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measured_sources():
    extra = ("tools/check_gate_timing.py", "examples/timing/spi_original_hold5.json",
             "examples/timing/spi_reordered_hold5.json")
    return {**source_hashes(), **{name: sha(ROOT / name) for name in extra}}


def environment():
    env = os.environ.copy()
    for key in ("SIM", "TOPLEVEL", "TOPLEVEL_LANG", "MODULE", "GATES", "VERILOG_SOURCES",
                "COCOTB_TEST_MODULES", "COCOTB_TESTCASE", "COCOTB_TEST_FILTER", "TESTCASE",
                "COCOTB_RESULTS_FILE", "SIM_BUILD", "COMPILE_ARGS", "EXTRA_ARGS", "SIM_ARGS",
                "PLUSARGS", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHONOPTIMIZE",
                "PYTHONPATH", "PYTHONHOME", "COCOTB_RESOLVE_X", "CMD", "ICARUS_BIN_DIR"):
        env.pop(key, None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["COCOTB_RANDOM_SEED"] = "20260925"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def invoke(arguments, log, expected_code):
    command = [sys.executable, str(ROOT / "tools/check_program_timing.py"), *map(str, arguments)]
    with log.open("w") as stream:
        result = subprocess.run(command, env=environment(), stdout=stream,
                                stderr=subprocess.STDOUT, timeout=660)
    require(result.returncode == expected_code,
            f"Unexpected runner exit {result.returncode}; expected {expected_code}. See {log}")
    return result.returncode


def measured(bundle, directory):
    validate_bundle(bundle)
    checks = check_evidence(bundle, directory / "replay/results.xml",
                            directory / "replay/rtl-metrics.json")
    rows = read(directory / "replay/rtl-metrics.json")["cases"]
    identity = next(case["id"] for case in bundle["cases"]
                    if case["command"] == 1 and case["phase_units"] == 0)
    return checks, next(row for row in rows if row["id"] == identity)


def waveform(original, reordered, bit, requirement_ns):
    """Draw only measured MISO transitions relative to the measured sample edge."""
    left, right, width = -100, 400, 720
    x = lambda ns: 160 + (ns - left) * width / (right - left)
    parts = ['<svg viewBox="0 0 960 250" role="img" aria-label="Measured MISO hold at the same SPI sample edge">']
    parts += [f'<rect x="{x(0)}" y="35" width="{x(requirement_ns)-x(0)}" height="160" fill="#e7f2e8"/>']
    for ns in (-100, 0, 100, 200, 250, 300, 400):
        parts += [f'<line x1="{x(ns)}" x2="{x(ns)}" y1="35" y2="195" stroke="#ccd4dc"/>',
                  f'<text x="{x(ns)}" y="222" text-anchor="middle">{ns}</text>']
    for row, label, y, color in ((original, "Original", 80, "#277344"),
                                  (reordered, "Reordered", 150, "#bd3737")):
        origin = row["response_sample_units"][bit]
        transitions = [((event["time_units"] - origin) * UNIT_NS, event["value"], event["enabled"])
                       for event in row["miso_transitions"]]
        value, enabled = next((v, e) for t, v, e in reversed(transitions) if t <= left)
        level = lambda v, e: y + (12 if not e else -12 if v else 12)
        points = [(x(left), level(value, enabled))]
        for t, v, e in transitions:
            if left < t <= right:
                require(e, "Waveform window includes released MISO; do not draw it as a driven bit")
                points += [(x(t), level(value, enabled)), (x(t), level(v, e))]
                value, enabled = v, e
        points.append((x(right), level(value, enabled)))
        parts += [f'<text x="20" y="{y+5}">{label}</text>',
                  f'<polyline points="{" ".join(f"{a},{b}" for a,b in points)}" fill="none" stroke="{color}" stroke-width="3"/>']
    parts += [f'<line x1="{x(0)}" x2="{x(0)}" y1="20" y2="195" stroke="#172c42" stroke-width="2"/>',
              f'<text x="{x(0)}" y="17" text-anchor="middle">Sample</text>',
              f'<text x="{x(requirement_ns)}" y="17" text-anchor="middle">Hold deadline</text>',
              '<text x="520" y="247" text-anchor="middle">Nanoseconds after sample, shaded region must remain stable</text></svg>']
    return "".join(parts)


def presentation(output, report, bundles, observations):
    witness = report["witness"]
    rows = []
    for scene in report["scenes"]:
        name = scene["name"]
        rows.append(f'<tr><td>{escape(scene["label"])}</td><td>{scene["required_hold_ns"]:g} ns</td>'
                    f'<td>0x{scene["response"]:02x}</td><td>{scene["sample_hold_ns"]:g} ns</td>'
                    f'<td>{"Reject: hold violation" if scene["verdict"] == "counterexample" else "Compatible"}</td>'
                    f'<td><a href="{name}/bundle.json">Bundle</a>, '
                    f'<a href="{name}/replay/rtl-metrics.json">Pin observations</a></td></tr>')
    words = "\n".join(name + ": " + " ".join(f"{word:04x}" for word in bundles[name]["contract"]["program"])
                       for name in ("original_hold5", "reordered_hold5"))
    svg = waveform(observations["original_hold5"], observations["reordered_hold5"], witness["bit_index"],
                   witness["required_hold_ns"])
    document = f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Correct byte, incompatible timing</title>
<style>body{{max-width:1060px;margin:48px auto;padding:0 24px;color:#172c42;background:#fbfcfd;font:17px/1.55 system-ui,sans-serif}}
h1{{font-size:42px;line-height:1.15;margin:12px 0}}h2{{font-size:23px;margin-top:34px}}.kicker{{color:#526578;font-size:13px;letter-spacing:1.5px;text-transform:uppercase}}
.lead{{font-size:22px;max-width:850px}}.card{{background:white;border:1px solid #dbe2e9;border-radius:12px;padding:22px;margin:24px 0}}
table{{width:100%;border-collapse:collapse;font-size:15px}}th,td{{text-align:left;padding:12px 9px;border-bottom:1px solid #e3e8ed}}th{{color:#526578}}
a{{color:#165c9c}}svg{{width:100%;min-width:640px;font:14px system-ui}}.wave{{overflow-x:auto}}pre{{overflow:auto;background:#eef2f6;padding:15px;font-size:13px}}.note{{color:#526578;font-size:15px}}
@media(max-width:700px){{h1{{font-size:32px}}.table{{overflow:auto}}body{{margin:24px auto}}}}</style>
<p class="kicker">Programmable protocol ASIC, reproducible digital demonstration</p>
<h1>Correct byte.<br>Incompatible timing.</h1>
<p class="lead">The reordered SPI program returns <strong>0x{witness['response']:02x}</strong>, yet changes MISO
after <strong>{witness['observed_hold_ns']:g} ns</strong>. This synthetic receiver contract requires <strong>{witness['required_hold_ns']:g} ns</strong> of hold.</p>
<div class="card">Exact downloadable words → explicit receiver contract → limiting edge → independent pin replay</div>
<h2>Choose the program for the declared contract</h2>
<p>Every scene uses command 0x01, a 20 MHz core and 250 ns high / 250 ns low SPI clocks.
Only the program or receiver hold requirement changes. The table measures the same phase-zero
sample, bit index {witness['bit_index']} (MSB first); compatibility refers to the declared digital contract.</p>
<p class="note">The 250 ns hold limit is constructed. A separate STM32F411RE check found that both
unchanged programs meet its actual 4 ns setup and 7.5 ns hold limits under the selected ideal
nominal 2 MHz waveform. This example is not a demonstrated real-device failure.</p>
<div class="table"><table><thead><tr><th>Program</th><th>Required hold</th><th>Received</th><th>Measured hold</th><th>Decision</th><th>Evidence</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<h2>The limiting edge</h2><div class="card wave">{svg}</div>
<p>The sample occurs at {witness['sample_ns']:g} ns and the reordered MISO transition at
{witness['next_transition_ns']:g} ns relative to the replay origin. The next transition occurs
{witness['required_hold_ns']-witness['observed_hold_ns']:g} ns too early. Bytes, drive ownership, setup and completion checks still pass.</p>
<h2>Replay without rerunning analysis</h2>
<p>A separate process replays the exported failing bundle and reproduces the measured observations.
A deliberately altered expected hold value, with recomputed bundle hashes, is rejected by the pin replay.</p>
<ul>
  <li><a href="detached/report.json">Detached result</a></li>
  <li><a href="negative/report.json">Negative control</a></li>
  <li><a href="report.json">Complete run record</a></li>
</ul>
<details><summary>Exact instruction words (hexadecimal)</summary><pre>{escape(words)}</pre></details>
<h2>What this establishes</h2>
<p>This is a compact demonstration of explicit program timing limits and portable evidence.
The three demo contracts cover one byte and one clock-width pair under the stated common-phase model.
The five primary RTL replays include both representative phases for passing scenes and the failing witness.
Broader SPI/UART coverage and the official physical build are recorded separately in the repository.</p>
<p class="note">This command runs behavioral RTL, using the same core sources as the recorded official build.
It does not rebuild the ASIC or replay its mapped netlist. No SDF, electrical loading, pad delay,
metastability or silicon behavior is modeled. Prior work establishes the underlying techniques;
this demonstration does not establish first invention or competition selection.</p></html>'''
    (output / "index.html").write_text(document)


def run(output, report):
    before = measured_sources()
    official = read(ROOT / "results/physical_closure_ci.json")
    for path in ("src/project.v", "src/programmable_output.v"):
        require(sha(ROOT / path) == official["source_sha256"][path], "Core differs from recorded physical build")
    compiler = ROOT / "build/tools/oss-cad-suite/bin/iverilog"
    if not compiler.exists():
        compiler = Path(shutil.which("iverilog") or "/missing-iverilog")
    require(compiler.is_file(), "Icarus Verilog is required; see demo/timing/README.md")
    version = subprocess.run([str(compiler), "-V"], capture_output=True, text=True, check=True)
    report.update(source_sha256=before, python=platform.python_version(), platform=platform.platform(),
                  cocotb=importlib.metadata.version("cocotb"), iverilog=version.stdout.splitlines()[0],
                  official_source_commit=official["source_commit"],
                  official_record_sha256=sha(ROOT / "results/physical_closure_ci.json"), scenes=[])
    packages = list((ROOT / "demo/timing").rglob("*"))
    report["demo_input_sha256"] = {str(p.relative_to(ROOT)): sha(p) for p in packages
                                   if p.is_file() and "__pycache__" not in p.parts}
    bundles, observations = {}, {}
    for name, label, expected, source in SCENES:
        contract_path = ROOT / "demo/timing/contracts" / (name + ".json")
        contract = read(contract_path)
        require(contract["program"] == read(ROOT / "examples/timing" / (source + ".json"))["program"],
                "Demo changed the recorded program words")
        expected_hold = 1 if name == "reordered_hold1" else 5
        require(contract["commands"] == [1] and contract["timing"] == dict(
            high_clocks=[5], low_clocks=[5], setup_clocks=1, hold_clocks=expected_hold),
            "Demo changed its declared input family")
        scene = output / name
        print(f"{label}, hold {contract['timing']['hold_clocks'] * 50} ns: analyzing and replaying...", flush=True)
        invoke(["--contract", contract_path, "--output-dir", scene, "--replay"], output / (name + ".log"),
               1 if expected == "counterexample" else 0)
        result, bundle = read(scene / "report.json"), read(scene / "bundle.json")
        require(result["status"] == expected and result["replay"]["passed"], "Unexpected scene verdict")
        checks, observation = measured(bundle, scene)
        bundles[name], observations[name] = bundle, observation
        report["scenes"].append(dict(name=name, label=label, verdict=expected, replay=checks,
                                    required_hold_ns=contract["timing"]["hold_clocks"] * 50,
                                    response=observation["response"], contract_sha256=sha(contract_path)))
    bad = observations["reordered_hold5"]
    bit = min(range(8), key=lambda i: bad["hold_units"][i])
    sample = bad["response_sample_units"][bit]
    transition = next(e["time_units"] for e in bad["miso_transitions"] if e["time_units"] > sample)
    require(transition - sample == bad["hold_units"][bit] == 64, "Expected measured 200 ns hold not reproduced")
    require(bad["response"] == bad["command_readback"] == 1, "Correct byte was not reproduced")
    require(report["scenes"][2]["replay"]["violations"][0]["requirements"] == ["hold"], "Failure is not hold-only")
    for scene in report["scenes"]:
        scene["sample_hold_ns"] = observations[scene["name"]]["hold_units"][bit] * UNIT_NS
    report["witness"] = dict(response=bad["response"], bit_index=bit, sample_ns=sample * UNIT_NS,
                             next_transition_ns=transition * UNIT_NS, observed_hold_ns=64 * UNIT_NS,
                             required_hold_ns=250)
    detached = output / "detached"
    invoke(["--replay-only", output / "reordered_hold5/bundle.json", "--output-dir", detached],
           output / "detached.log", 0)
    report["detached_replay"], _ = measured(bundles["reordered_hold5"], detached)
    require(read(detached / "report.json")["status"] == "reproduced", "Detached replay failed")

    # This mutation remains a valid hold-only counterexample after rehashing.
    # Only a fresh pin measurement can expose its deliberately wrong duration.
    changed = deepcopy(bundles["reordered_hold5"])
    changed["cases"][0]["expected"]["hold_units"][bit] -= 1
    changed["analysis"]["rows"][0]["counterexample"]["expected"]["hold_units"][bit] -= 1
    changed["cases_sha256"] = digest(changed["cases"])
    changed["analysis_sha256"] = digest(changed["analysis"])
    validate_bundle(changed)
    write_json(output / "altered-bundle.json", changed)
    invoke(["--replay-only", output / "altered-bundle.json", "--output-dir", output / "negative"],
           output / "negative.log", 2)
    negative = read(output / "negative/replay/rtl-metrics.json")
    expected_mismatch = dict(id=changed["cases"][0]["id"], field="hold_units",
                             expected=changed["cases"][0]["expected"]["hold_units"],
                             actual=bad["hold_units"])
    require(negative["status"] == "failed" and negative["mismatches"] == [expected_mismatch],
            "Negative control did not detect the exact altered hold")
    negative_xml = ET.parse(output / "negative/replay/results.xml")
    tests = list(negative_xml.iter("testcase"))
    failures = list(negative_xml.iter("failure"))
    require(len(tests) == len(failures) == 1 and tests[0].get("classname") == "test_spi_timing_contract"
            and tests[0].get("name") == "spi_timing_witnesses_replay"
            and tests[0].find("failure") is not None
            and not list(negative_xml.iter("error")) and not list(negative_xml.iter("skipped")),
            "Negative control did not fail exactly the expected simulation test")
    report["negative_control"] = dict(passed=True, changed_expected_hold_units=[64, 63],
                                      recomputed_hashes=True, mismatch=negative["mismatches"][0])
    require(measured_sources() == before, "Source changed during the demonstration")
    require(all(sha(ROOT / p) == h for p, h in report["demo_input_sha256"].items()), "Demo inputs changed")
    report["status"] = "passed"
    presentation(output, report, bundles, observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    try:
        output.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        parser.error(f"Use a new writable output directory: {error}")
    started = time.monotonic()
    report = dict(schema_version=1, status="incomplete", scope="Compact SPI digital timing demo; behavioral RTL without SDF")
    write_json(output / "report.json", report)
    try:
        run(output, report)
    except Exception as error:
        report.update(status="failed", error=f"{type(error).__name__}: {error}")
    report["elapsed_seconds"] = round(time.monotonic() - started, 3)
    report["artifacts_sha256"] = {str(p.relative_to(output)): sha(p) for p in output.rglob("*")
                                  if p.is_file() and p != output / "report.json"}
    write_json(output / "report.json", report)
    print(json.dumps({"status": report["status"], "report": str(output / "report.json"),
                      "error": report.get("error")}), flush=True)
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
