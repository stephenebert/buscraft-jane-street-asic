#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent release-container provenance, raw-wire and minimality audit.

The observer, legal-operation interpretation and corruption controls are reused
from the frozen historical auditor. Container provenance is checked here without
importing the replay adapter, compiler, generator or reduction implementation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.witness_reduction import audit as wire
from tools.retained_source_versions import CURRENT, CURRENT_COMMIT
from experiments.witness_reduction.audit import (
    require, sha, read, contained, nonnegative_number, canonical_actions, size,
    size_tuple, key, neighbors, apply_operation, corruption_controls, csv_rows,
    classify, RECIPE, HALF, PHASE, PROGRAMS, PLAN_SHA256)

HERE = 'experiments/witness_reduction/'
ALGORITHMS = ('ordinary', 'event_priority')
INPUTS = (
    'LICENSE', 'tools/protocol_program.py', 'tools/uart_program.py', 'test/test_programmable_output.py',
    'tools/hardware_profile.py', 'tools/retained_source_versions.py', 'tools/evidence_source_policy.py',
    'src/project.v', 'src/programmable_output.v',
    'experiments/robust_trigger/run.py', 'experiments/robust_trigger/stimulus.py',
    'experiments/robust_trigger/program.py', 'experiments/robust_trigger/plan.json',
    'experiments/transaction_lifetime/program.py', 'experiments/transaction_lifetime/audit.py',
    'experiments/transaction_lifetime/run.py', 'experiments/transaction_lifetime/repair_run.py',
    'experiments/transaction_lifetime/plan.json', 'experiments/transaction_lifetime/repair-plan.json',
) + tuple(HERE + name for name in ('plan.json', 'grammar.py', 'reduce.py', 'replay.py', 'audit.py',
                                   'reviewer.py', 'reviewer_audit.py', 'viewer.py'))
# The original auditor retains its historical source hashes. This execution
# adapter binds the repaired helpers explicitly and still checks the same words.
FROZEN = dict(wire.PRESERVED, **{name: CURRENT[name] for name in
    ('tools/protocol_program.py', 'tools/uart_program.py', 'tools/hardware_profile.py')})
FROZEN.update({
    HERE + 'grammar.py': 'c879e24ac2e14d85b5e8586dd4ab390e959873e7b0dd506b8e257de3cd096f53',
    HERE + 'reduce.py': 'd14f0ed53b0f5f655d33bdc7d451296a887b92787ddc06f3d0c8ece2c99cf6fd',
    HERE + 'replay.py': 'dd9c07192bbece82ce69f85914829b46f68b9d7c2d139e4c861dde3d376cba2b',
    HERE + 'audit.py': 'a5df8f71588216c3b8fb8a0b45d9b1b73dbfbf0c6507758f11f98e21dcd47ca4',
})


def runtime_identity(directory):
    runtime = read(directory / 'runtime.json')
    images, configs = (read(directory / name) for name in ('container-image.json', 'container-config.json'))
    require(type(images) is list and len(images) == 1 and type(configs) is list and len(configs) == 1,
            'Container identity must be a single inspect result')
    image, config = images[0], configs[0]
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', image['Id']) and image['Id'] == config['Image'] == runtime['Id'],
            'Inspected and executed immutable runtime identities differ')
    require(image['Os'] == runtime['Os'] == 'linux' and image['Architecture'] == runtime['Architecture'] == 'arm64',
            'Unexpected runtime platform')
    require(runtime['schema'] == 'release-witness-runtime-v1' and runtime['network'] == 'none' and
            runtime['mode'] == 'existing_readonly_reviewer_container', 'Unrecognized container execution mode')
    host = config['HostConfig']
    require(host['NetworkMode'] == 'none' and host['ReadonlyRootfs'] is True and '/work/build' in host['Tmpfs'],
            'Container is not offline/read-only or historical build artifacts are visible')
    mounts = {m['Destination']: m for m in config['Mounts']}
    require(mounts['/work']['RW'] is False and mounts['/work/build/reviewer-output']['RW'] is True and
            mounts['/work/build/reviewer-output/source']['RW'] is False, 'Source/evidence mount permissions changed')
    require(runtime['source_container_path'] == '/work' and
            Path(runtime['output_container_path']).is_relative_to('/work/build/reviewer-output') and
            '..' not in Path(runtime['output_container_path']).parts, 'Unbound source/output container paths')
    require(runtime['image_sha256'] == sha(directory / 'container-image.json') and
            runtime['config_sha256'] == sha(directory / 'container-config.json'), 'Runtime inspection receipt changed')
    require(Path(runtime['python_executable']).is_absolute(), 'Python worker executable is not absolute')
    require(set(runtime['tools']) == {'iverilog', 'vvp'}, 'Simulator tool identities missing')
    for name, tool in runtime['tools'].items():
        require(tool['path'] == '/opt/oss-cad-suite/bin/' + name and
                re.fullmatch(r'[0-9a-f]{64}', tool['sha256']) and Path(tool['resolved_path']).is_absolute(),
                'Simulator executable identity malformed')
        executable = Path(tool['path'])
        if executable.is_file():
            require(sha(executable) == tool['sha256'] and str(executable.resolve()) == tool['resolved_path'],
                    'Current container simulator differs from recorded runtime')
    return runtime


def provenance(directory):
    require(sha(directory / 'plan.json') == PLAN_SHA256, 'Frozen plan changed')
    plan, manifest = read(directory / 'plan.json'), read(directory / 'source-manifest.json')
    require(set(manifest) == set(INPUTS), 'Incomplete or additional source snapshot inputs')
    snapshot = directory / 'source'
    require({str(p.relative_to(snapshot)) for p in snapshot.rglob('*') if p.is_file()} == set(manifest),
            'Snapshot has missing or unlisted source files')
    for name, checksum in manifest.items():
        source = contained(snapshot, name)
        require(not source.is_symlink() and sha(source) == checksum == sha(contained(ROOT, name)),
                'Snapshot/current source differs: ' + name)
        require(source.stat().st_mode & 0o222 == 0, 'Exported source file is writable: ' + name)
    require(all(p.stat().st_mode & 0o222 == 0 for p in [snapshot] + [p for p in snapshot.rglob('*') if p.is_dir()]),
            'Exported source directories are writable')
    for name, checksum in FROZEN.items():
        require(manifest[name] == checksum, 'Frozen executable source changed: ' + name)
    runtime = runtime_identity(directory.parent)
    runtime['run_directory'] = str(Path(runtime['output_container_path']) / directory.name)
    require(read(directory / 'runtime.json') == runtime, 'Algorithm used a different runtime binding')
    require(plan['recipe'] == RECIPE and plan['half_period_ps'] == HALF and plan['phase_ps'] == PHASE,
            'Frozen recipe/cadence/phase changed')
    return plan, manifest, runtime


def validate_program(directory, variant):
    firmware = read(directory / "firmware.json")
    require(set(firmware) == {"mcp"}, "wrong firmware recipe set")
    program = firmware["mcp"]
    require(set(program) == {"engines", "bits_per_word", "program_sha256"} and
            program["bits_per_word"] == 16 and len(program["engines"]) == 1 and
            set(program["engines"][0]) == {"words"}, "program shape changed")
    words = program["engines"][0]["words"]
    count, digest = PROGRAMS[variant]
    require(len(words) == count and all(type(w) is int and 0 <= w < 65536 for w in words),
            "loaded firmware word count/range changed")
    bare = {k: v for k, v in program.items() if k != "program_sha256"}
    require(hashlib.sha256(json.dumps(bare, sort_keys=True).encode()).hexdigest() ==
            program["program_sha256"] == digest, "loaded firmware identity changed")
    require([int(v, 16) for v in (directory / "programs/mcp-0.hex").read_text().splitlines()] == words,
            "HEX differs from declared firmware")
    bench = (directory / "bench.v").read_text()
    require(not re.search(r"\bdut\s*\.", bench), "bench accesses internal DUT signals")
    require(re.findall(r'\$readmemh\("programs/([^"/]+)",memory,0,(\d+)\);', bench) ==
            [("mcp-0.hex", str(count - 1))], "bench does not load the bound HEX")
    require(f"for(i=0;i<{count};i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end" in bench and
            "tt_um_stephen_ebert_protocol dut(.*);" in bench, "public loader binding changed")
    return dict(words=count, program_sha256=digest)



def audit_case(directory, run, request, runtime):
    execution = read(directory / "execution.json")
    require(execution["schema"] == "release-witness-case-v1" and execution["status"] == "complete" and execution["evaluation_id"] == request["evaluation_id"] and
            execution["variant"] == request["variant"], "incomplete/misidentified execution")
    require(execution["image"] == runtime["Id"] and execution["network"] == "none" and
            execution["mode"] == runtime["mode"] and execution["runtime_sha256"] == sha(run / "runtime.json") and
            execution["source_unchanged"] is True and execution["snapshot_unchanged"] is True and
            execution["plan_sha256"] == PLAN_SHA256 and
            execution["source_manifest_sha256"] == sha(run / "source-manifest.json"),
            "case source/runtime/plan binding changed")
    require(execution["returncodes"] == dict(materialize=0, compile=0, simulation=0, classify=0),
            "execution command did not succeed")
    nonnegative_number(execution["elapsed_s"], "execution elapsed time")
    require(execution["elapsed_s"] == request["elapsed_s"], "case elapsed time differs from request receipt")
    hashes = execution["artifact_sha256"]
    expected_artifacts = {"actions.json", "stimulus.json", "firmware.json", "programs/mcp-0.hex", "bench.v",
                          "commands.json", "materialize.log", "compile.log", "simulation.log", "classification.log",
                          "raw/witness.csv", "observations.json", "classification.json", "generation.json",
                          "simulation.vvp"}
    require(set(hashes) == expected_artifacts, "case artifact binding set differs")
    require({str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()} ==
            expected_artifacts | {"execution.json"}, "case has missing or unlisted artifacts")
    for name, digest in hashes.items():
        require(sha(contained(directory, name)) == digest, "case artifact changed: " + name)
    actions = canonical_actions(read(directory / "actions.json"))
    require(actions == request["actions"], "request actions differ from executed case")
    program = validate_program(directory, request["variant"])
    compiler = "experiments/" + ("robust_trigger" if request["variant"] == "original" else "transaction_lifetime") + "/program.py"
    require(read(directory / "generation.json") == dict(size=size(actions), variant=request["variant"],
            compiler=compiler, **program), "generation receipt differs from bound actions/firmware")
    commands = read(directory / "commands.json")
    require(set(commands) == {"materialize", "compile", "simulation", "classify"}, "wrong command ledger")
    case_path = Path(runtime['run_directory']) / 'cases' / request['evaluation_id']
    snapshot_path = Path(runtime['run_directory']) / 'source'
    require(execution['cwd'] == str(case_path), 'Replay did not use its declared case working directory')
    worker = [runtime['python_executable'], '-B', '-I', str(snapshot_path / HERE / 'reviewer.py')]
    expected = dict(
        materialize=worker + ['--worker', 'materialize', '--case', str(case_path), '--variant', request['variant']],
        compile=['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', 'bench', '-o',
                 str(case_path / 'simulation.vvp'), str(case_path / 'bench.v'),
                 str(snapshot_path / 'src/project.v'), str(snapshot_path / 'src/programmable_output.v')],
        simulation=['/opt/oss-cad-suite/bin/vvp', str(case_path / 'simulation.vvp')],
        classify=worker + ['--worker', 'classify', '--case', str(case_path)])
    require(commands == expected, 'Direct subprocess command inputs differ from bound snapshot/case')
    bench = (directory / 'bench.v').read_text()
    require(re.findall(r'\$fopen\("([^"\n]+)"', bench) == ['raw/witness.csv'],
            'Bench does not record the audited raw wire file')
    log = (directory / "simulation.log").read_text()
    require("CASE_COMPLETE witness" in log and "MATRIX_COMPLETE" in log, "simulation completion absent")
    rows = csv_rows(directory / "raw/witness.csv")
    require(rows == read(directory / "observations.json"), "observations differ from raw simulator CSV")
    stimulus = read(directory / "stimulus.json")
    require(stimulus["spec"] == dict(id="witness", recipe="mcp", half_period_ps=HALF, phase_ps=PHASE),
            "stimulus metadata differs from frozen scope")
    observed_events = [[0, rows[0]["stimulus_drive"]]] + [[b["t_ps"] - 1, b["stimulus_drive"]]
        for a, b in zip(rows, rows[1:]) if a["stimulus_drive"] != b["stimulus_drive"]]
    require(stimulus["events"] == observed_events and stimulus["duration_ps"] == rows[-1]["t_ps"] - 2,
            "raw driven bus differs from the saved stimulus")
    bench = (directory / "bench.v").read_text()
    expected_delays, previous = [], 0
    for timestamp, value in stimulus["events"][1:]:
        expected_delays.append((str(timestamp - previous), str(value)))
        previous = timestamp
    require(re.findall(r"#(\d+) stimulus_drive=(\d+);", bench) == expected_delays and
            f"#{stimulus['duration_ps'] - previous};#2;last_row=~96'b0;sample;record=0;$fclose(fd);" in bench,
            "bench does not drive exactly the recorded stimulus")
    result = classify(rows, actions, RECIPE, HALF, PHASE)
    require(result == read(directory / "classification.json") == request["audit"] and
            result["classification"] == request["classification"], "saved classification differs from independent raw audit")
    return dict(actions=actions, rows=rows, audit=result, execution=execution, program=program,
                artifact_sha256=hashes, execution_sha256=sha(directory / "execution.json"))



def audit_algorithm(directory):
    directory = Path(directory).resolve()
    plan, manifest, runtime = provenance(directory)
    result, execution = read(directory / "result.json"), read(directory / "execution.json")
    require(result["schema"] == "witness-reduction-result-v1" and
            result["algorithm"] in ("ordinary", "event_priority") and result["plan_sha256"] == PLAN_SHA256 and
            result["seed"] == plan["seed"] and result["source_unchanged"] is True, "run/result identity changed")
    require(execution["schema"] == "release-witness-execution-v1" and execution["status"] == "complete" and
            execution["plan_sha256"] == PLAN_SHA256 and execution["image"] == runtime["Id"] and
            execution["network"] == "none" and execution["source_unchanged"] is True and
            execution["snapshot_unchanged"] is True and execution["mode"] == runtime["mode"] and
            execution["runtime_sha256"] == sha(directory / "runtime.json"),
            "run execution is incomplete or unbound")
    require(execution["source_manifest_sha256"] == sha(directory / "source-manifest.json") and
            execution["requests_sha256"] == sha(directory / "requests.jsonl"), "run manifest/ledger digest changed")
    status = read(directory / 'status.json')
    require(status == dict(status='complete', request_count=execution['request_count'],
        execution_count=execution['execution_count'], cache_hits=execution['cache_hits'],
        source_unchanged=True, snapshot_unchanged=True), 'Final status differs from execution accounting')
    requests = [json.loads(line) for line in (directory / "requests.jsonl").read_text().splitlines()]
    require(requests and all(type(request) is dict for request in requests), "empty or malformed request ledger")
    seen, cases, by_id = {}, {}, {}
    purpose_ids = {purpose: [] for purpose in ("search", "certification", "repair")}
    costs = {purpose + suffix: 0 for purpose in purpose_ids for suffix in ("_replays", "_cache_hits")}
    for number, request in enumerate(requests, 1):
        call_id = request["call_id"]
        require(call_id == f"req{number:06d}", "request ledger is not complete and chronological")
        require(request["variant"] in PROGRAMS and request["purpose"] in purpose_ids and
                type(request["cache_hit"]) is bool, "unknown request variant/purpose/cache state")
        require((request["variant"] == "repaired") == (request["purpose"] == "repair"),
                "repaired and original cost categories mixed")
        actions = canonical_actions(request["actions"])
        require(request["size"] == size(actions), "request size differs from decoded grammar")
        nonnegative_number(request["elapsed_s"], "request elapsed time")
        purpose_ids[request["purpose"]].append(call_id)
        costs[request["purpose"] + ("_cache_hits" if request["cache_hit"] else "_replays")] += 1
        cache_key = (request["variant"], key(actions))
        if request["cache_hit"]:
            require(cache_key in seen, "cache hit has no earlier request in this run")
            prior = seen[cache_key]
            for field in ("evaluation_id", "case_path", "classification", "audit", "size", "actions", "variant"):
                require(request[field] == prior[field], "cache hit changed cached evidence: " + field)
        else:
            require(cache_key not in seen, "duplicate uncached replay defeats declared per-run cache")
            evaluation_id = f"case{len(cases) + 1:06d}"
            require(request["evaluation_id"] == evaluation_id and request["case_path"] == "cases/" + evaluation_id,
                    "case numbering/path changed or refers to another run")
            case_dir = contained(directory, request["case_path"])
            cases[evaluation_id] = audit_case(case_dir, directory, request, runtime)
            seen[cache_key] = request
        by_id[call_id] = request
    require({p.name for p in (directory / "cases").iterdir()} == set(cases), "missing or unlogged case artifacts")
    require(execution["cases"] == {eid: case["execution_sha256"] for eid, case in cases.items()},
            "case receipts differ from run execution ledger")
    totals = dict(total_replays=len(cases), total_requests=len(requests),
                  total_cache_hits=sum(r["cache_hit"] for r in requests))
    require(execution["request_count"] == totals["total_requests"] and
            execution["execution_count"] == totals["total_replays"] and
            execution["cache_hits"] == totals["total_cache_hits"], "execution costs differ from full request ledger")
    require(len(cases) <= plan["budget"]["maximum_uncached_replays_per_algorithm"], "frozen replay budget exceeded")
    require(result["request_ids_by_purpose"] == purpose_ids, "result omitted/reclassified requests")
    summary = result["summary"]
    for name, count in {**costs, **totals}.items():
        require(type(summary[name]) is int and summary[name] == count, "reported cost differs: " + name)
    for purpose in purpose_ids:
        name = purpose + "_seconds"
        seconds = sum(request["elapsed_s"] for request in requests if request["purpose"] == purpose)
        nonnegative_number(summary[name], name)
        require(summary[name] == seconds, "reported phase time differs from request ledger: " + name)
        costs[name] = seconds
    nonnegative_number(summary["wall_seconds"], "wall time")
    nonnegative_number(execution["elapsed_s"], "execution wall time")
    uncached_seconds = sum(case["execution"]["elapsed_s"] for case in cases.values())
    require(summary["wall_seconds"] >= uncached_seconds and execution["elapsed_s"] >= uncached_seconds,
            "reported wall time is shorter than its sequential uncached replays")
    require(summary["initial_size"] == size(plan["seed"]) and
            summary["final_size"] == size(result["final_actions"]), "reported endpoint size changed")
    initial = by_id[result["initial_request_id"]]
    require(initial == requests[0] and initial["purpose"] == "search" and initial["variant"] == "original" and
            initial["actions"] == plan["seed"] and initial["classification"] == "same_fault", "initial seed did not fail as declared")
    current, previous_request = canonical_actions(plan["seed"]), 0
    accepted = []
    for step in result["accepted_steps"]:
        request = by_id[step["request_id"]]
        require(step["before"] == current, "accepted shrink path is discontinuous")
        candidate = apply_operation(current, step["operation"])
        require(step["after"] == candidate == request["actions"] and size_tuple(candidate) < size_tuple(current),
                "accepted step differs from declared operation or fails to shrink")
        require(request["classification"] == "same_fault" and request["variant"] == "original" and
                request["purpose"] == "search", "accepted shrink did not preserve original fault")
        request_number = int(request["call_id"][3:])
        require(request_number > previous_request, "accepted steps are not chronological")
        previous_request = request_number
        current = candidate
        accepted.append(dict(operation=step["operation"], request_id=step["request_id"], size=size(candidate)))
    final_actions = canonical_actions(result["final_actions"])
    require(read(directory / "witness.json") == final_actions, "Saved witness differs from final actions")
    require(current == final_actions, "final actions differ from accepted path")
    final_request = by_id[result["final_original_request_id"]]
    require(final_request["actions"] == final_actions and final_request["variant"] == "original" and
            final_request["purpose"] == "certification" and final_request["classification"] == "same_fault",
            "final original witness does not reproduce the frozen fault")
    repair_request = by_id[result["repair_request_id"]]
    require(repair_request["actions"] == final_actions and repair_request["variant"] == "repaired" and
            repair_request["purpose"] == "repair" and repair_request["classification"] == "pass",
            "final witness fails the existing repair")
    expected, used = [], set()
    for operation, actions in neighbors(final_actions):
        if key(actions) not in used:
            expected.append((operation, actions))
            used.add(key(actions))
    certification = result["certification"]
    require(len(certification) == len(expected), "single-operation certification is incomplete")
    certificates = []
    for record, (operation, actions) in zip(certification, expected):
        require(record["operation"] == operation and record["actions"] == actions,
                "certified neighbors differ from independently enumerated frozen operations")
        request = by_id[record["request_id"]]
        require(request["purpose"] == "certification" and request["variant"] == "original" and
                request["actions"] == actions and request["classification"] in ("pass", "other_failure"),
                "a smaller neighbor retains the fault or lacks valid wire evidence")
        certificates.append(dict(operation=operation, size=size(actions), request_id=record["request_id"],
                                 classification=request["classification"]))
    require(set(purpose_ids["certification"]) == {result["final_original_request_id"]} |
            {record["request_id"] for record in certification}, "unaccounted certification request")
    require(purpose_ids["repair"] == [result["repair_request_id"]], "repair replay categories changed")
    quiet = []
    for index, action in enumerate(final_actions):
        matches = [by_id[record["request_id"]] for record in certification if record["actions"] == [action]]
        require(matches, "each-final-action-alone control is missing from minimality evidence")
        require(all(r["classification"] == "pass" and r["audit"]["event_rises_ps"] == [] and
                    r["audit"]["final_event"] == 0 for r in matches), "final action alone is not quiet")
        quiet.append(dict(action_index=index, request_id=matches[0]["call_id"], classification="pass", event_count=0))
    original, repaired = cases[final_request["evaluation_id"]], cases[repair_request["evaluation_id"]]
    controls = corruption_controls(original, repaired, final_actions)
    controls["each_final_action_alone"] = dict(passed=True, cases=quiet, execution="existing certification evidence")
    return dict(schema="release-witness-algorithm-audit-v1", status="accepted", directory=runtime["run_directory"],
                algorithm=result["algorithm"], plan_sha256=PLAN_SHA256, seed=plan["seed"], final_actions=final_actions,
                initial_size=size(plan["seed"]), final_size=size(final_actions),
                accepted_steps=accepted, certification=certificates, one_minimal=True,
                final_original=original["audit"], final_repaired=repaired["audit"],
                program_identities={variant: dict(words=count, program_sha256=digest)
                                    for variant, (count, digest) in PROGRAMS.items()},
                costs={**costs, **totals, "wall_seconds": summary["wall_seconds"],
                       "uncached_execution_seconds": sum(case["execution"]["elapsed_s"] for case in cases.values())},
                classifications={call_id: request["classification"] for call_id, request in by_id.items()},
                corruption_controls=controls, source_unchanged=True,
                source_manifest_sha256=sha(directory / "source-manifest.json"),
                result_sha256=sha(directory / "result.json"), requests_sha256=sha(directory / "requests.jsonl"),
                execution_sha256=sha(directory / "execution.json"),
                limitations=plan["limits"], seed_origin=plan["seed_origin"],
                comparison_limit="One known development seed; no new reduction method, unseen-fault, automatic-discovery, or overall superiority claim.")



def build_report(directory):
    """Recompute every semantic result. Used before initial report publication."""
    directory = Path(directory).resolve()
    runtime = runtime_identity(directory)
    require({p.name for p in directory.iterdir() if p.is_dir()} == set(ALGORITHMS),
            'Missing or additional algorithm execution directory')
    algorithms = {name: audit_algorithm(directory / name) for name in ALGORITHMS}
    manifests = [read(directory / name / 'source-manifest.json') for name in ALGORITHMS]
    require(manifests[0] == manifests[1], 'Algorithms ran different source inputs')
    require(all(result['algorithm'] == name for name, result in algorithms.items()), 'Algorithm directories swapped')
    require(algorithms['ordinary']['final_actions'] == algorithms['event_priority']['final_actions'],
            'Frozen pilot endpoints differ')
    # Costs are derived from every request/case ledger; no fixed 10/5-count acceptance shortcut.
    return dict(schema='release-witness-reduction-v1', status='passed', plan_sha256=PLAN_SHA256,
        runtime=runtime, algorithms=algorithms, source_sha256=manifests[0],
        helper_source_commit=CURRENT_COMMIT, historical_execution_is_current=False,
        artifact_sha256={str(p.relative_to(directory)): sha(p) for p in sorted(directory.rglob('*'))
                        if p.is_file() and p != directory / 'report.json'},
        limitations=read(directory / 'ordinary/plan.json')['limits'],
        scope='One known-defect development seed; resolved public-wire RTL replay only. No native driver execution, automatic discovery, unseen-fault or superiority claim.')


def audit_release(directory):
    """Return the exact saved report only after recomputing raw/provenance evidence."""
    directory = Path(directory).resolve()
    report = build_report(directory)
    require(read(directory / 'report.json') == report, 'Saved release report differs from recomputed evidence')
    require((directory / 'index.html').is_file(), 'Reduction evidence viewer missing')
    from experiments.witness_reduction.viewer import render
    require((directory / 'index.html').read_text() == render(report), 'Viewer differs from independently audited data')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    args = parser.parse_args()
    report = audit_release(args.run)
    print(json.dumps(dict(schema=report['schema'], status=report['status'],
          costs={name: result['costs'] for name, result in report['algorithms'].items()})))


if __name__ == '__main__':
    main()
