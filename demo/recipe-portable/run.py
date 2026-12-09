#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the flex-v3 recipe checks in a local Docker container.

Exit 0: qualified. Exit 1: valid experiment rejected the firmware. Exit 2:
invalid input, source, runtime or evidence. Existing output is never overwritten.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.recipe_source import check_recipe_source

LABEL = "org.protocol-emulator.recipe-dockerfile-sha256"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def checked(command, **kwargs):
    return subprocess.check_output(command, text=True, stderr=subprocess.PIPE, **kwargs).strip()


def local_docker():
    # Resolve once, then pin the endpoint. Never SSH or contact a remote daemon.
    if os.environ.get("DOCKER_CONTEXT"):
        endpoint = checked(["docker", "context", "inspect", os.environ["DOCKER_CONTEXT"],
                            "--format", "{{.Endpoints.docker.Host}}"])
    elif os.environ.get("DOCKER_HOST"):
        endpoint = os.environ["DOCKER_HOST"]
    else:
        endpoint = checked(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not endpoint.startswith(("unix://", "npipe://")):
        raise ValueError("Use a local Docker unix/named-pipe endpoint; remote Docker is unsupported")
    return ["docker", "--host", endpoint]


def docker_server(docker):
    try:
        return json.loads(checked(docker + ["version", "--format", "{{json .Server}}"], timeout=30))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        detail = error.stderr or str(error)
        if isinstance(detail, bytes):
            detail = detail.decode(errors="replace")
        raise ValueError(
            "The local Docker engine is not ready. Start Docker Desktop on macOS "
            "or your local Docker service on Linux, then run 'docker version' "
            "and confirm it includes a Server section. Keep this failed output "
            "and retry with a new --output directory. Docker reported: " + detail.strip()
        ) from error


def verify_image(info, target, dockerfile_hash):
    if info.get("Os") != "linux" or info.get("Architecture") != target.split("/")[1]:
        raise ValueError("Runtime image architecture differs from requested platform")
    if (info.get("Config", {}).get("Labels") or {}).get(LABEL) != dockerfile_hash:
        raise ValueError("Runtime image was not built from this pinned Dockerfile")
    identity = info.get("Id", "")
    if not identity.startswith("sha256:") or len(identity) != 71:
        raise ValueError("Runtime has no immutable image identity")
    return identity


def extract_source(archive, destination):
    with tarfile.open(archive) as stream:
        for member in stream.getmembers():
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError("Source archive contains an unsafe or unsupported entry")
        stream.extractall(destination)


def verify_result(directory, exit_code, external_candidate=None, expected=None):
    if exit_code not in (0, 1):
        detail = directory / "runtime-invalid.json"
        reason = json.loads(detail.read_text()).get("reason") if detail.is_file() else "see execution.log"
        raise ValueError(f"Runtime exited {exit_code}: {reason}")
    evidence = directory / "qualification"
    report = json.loads((evidence / "report.json").read_text())
    status = report.get("status")
    expected_exit = {"qualified": 0, "rejected": 1}.get(status)
    if expected_exit is None or exit_code != expected_exit:
        raise ValueError("Runtime exit and independent report disagree")
    if report.get("cases_total") != 120 or report.get("passed_cases", -1) + report.get("failed_cases", -1) != 120:
        raise ValueError("Qualification did not account for all 120 cases")
    if (status == "qualified") != (report["failed_cases"] == 0):
        raise ValueError("Qualification status disagrees with failed case count")
    qualified = evidence / "qualified.hex"
    if (status == "qualified") != qualified.is_file():
        raise ValueError("Only qualified firmware may receive qualified.hex")
    if qualified.is_file() and sha(qualified) != sha(evidence / "candidate.hex"):
        raise ValueError("Qualified firmware differs from tested firmware")
    if external_candidate is not None and external_candidate.read_bytes() != (evidence / "candidate-input.hex").read_bytes():
        raise ValueError("Executed external candidate differs from captured input")
    if expected is not None:
        for key, value in expected.items():
            if report.get(key) != value:
                raise ValueError("Independent report differs from requested " + key)
    return report


def validate_inputs(inputs, args):
    """Reuse the committed parser before downloading/building dependencies."""
    sys.path.insert(0, str(ROOT))
    from experiments.recipe_preflight.runner import normalize_recipe, parse_hex
    from tools.hardware_profile import profile
    normalize_recipe(json.loads((inputs / "recipe.json").read_text()))
    if args.candidate:
        parse_hex((inputs / "candidate.hex").read_bytes(), args.hardware_profile)
    mapping = tuple(map(int, args.pin_mapping.split(",")))
    mask = int(args.writable_mask, 0)
    selected = profile(args.hardware_profile, args.engine, pin_mapping=mapping, writable_mask=mask)
    if len(set(mapping)) != 4 or not mask & 4:
        raise ValueError("Recipe requires distinct mapped pins and writable logical event P2")
    return dict(hardware_profile=args.hardware_profile, engine=args.engine,
                pin_mapping=list(selected["pin_mapping"]), writable_mask=selected["writable_mask"])


def execute_owned(docker, name, command, log, cleanup):
    """A timed-out/interrupted Docker client must not leave its workload alive."""
    try:
        return subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=900)
    finally:
        cleanup["attempted"] = True
        try:
            result = subprocess.run(docker + ["rm", "--force", name], capture_output=True, text=True, timeout=30)
            cleanup["exit_code"] = result.returncode
            cleanup["detail"] = (result.stdout + result.stderr).strip()
            # --rm normally already removed the container on successful exit.
            cleanup["complete"] = result.returncode == 0 or "no such container" in result.stderr.lower()
            if not cleanup["complete"]:
                raise RuntimeError("Could not confirm cleanup of owned container " + name)
        except BaseException as error:
            cleanup["complete"] = False
            cleanup["error"] = str(error) or type(error).__name__
            raise


def prepare_runtime(docker, args, output, receipt):
    """Build or reuse the pinned image, then return its immutable ID."""
    runtime_context = output / "runtime-context"
    runtime_context.mkdir()
    (runtime_context / "Dockerfile").write_bytes(subprocess.check_output(
        ["git", "show", receipt["source_commit"] + ":demo/recipe-portable/Dockerfile"], cwd=ROOT))
    dockerfile_hash = sha(runtime_context / "Dockerfile")
    receipt["dockerfile_sha256"] = dockerfile_hash
    tag = "protocol-recipe:" + args.platform.split("/")[1] + "-" + dockerfile_hash[:16]
    inspection = subprocess.run(docker + ["image", "inspect", tag], capture_output=True, text=True)
    build = args.fresh_runtime or inspection.returncode != 0
    receipt["runtime_rebuilt"] = build
    if build:
        command = docker + ["build", "--builder", "default", "--platform", args.platform, "--progress", "plain",
                            "--label", LABEL + "=" + dockerfile_hash, "--tag", tag]
        if args.fresh_runtime:
            command += ["--no-cache", "--pull"]
        command += [str(runtime_context)]
        receipt["build_command"] = command[:1] + command[3:]
        with (output / "runtime-build.log").open("w") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1200)
    info = json.loads(checked(docker + ["image", "inspect", tag]))[0]
    identity = verify_image(info, args.platform, dockerfile_hash)
    receipt["runtime_image"] = {key: info.get(key) for key in ("Id", "Os", "Architecture", "RepoDigests", "Created")}
    return identity


def run_qualification(docker, args, output, inputs, identity, requested, receipt):
    """Run from a clean source archive and check the resulting report."""
    execution = output / "execution"
    execution.mkdir()
    with tempfile.TemporaryDirectory(prefix="recipe-source-") as temporary:
        scratch = Path(temporary)
        archive = scratch / "source.tar"
        with archive.open("wb") as target:
            subprocess.run(["git", "archive", "--format=tar", receipt["source_commit"]], cwd=ROOT, stdout=target, check=True)
        receipt["source_archive_sha256"] = sha(archive)
        source = scratch / "checkout"
        source.mkdir()
        extract_source(archive, source)
        container_name = "recipe-portable-" + uuid.uuid4().hex
        receipt["container_name"] = container_name
        receipt["container_cleanup"] = {}
        command = docker + ["run", "--rm", "--name", container_name, "--platform", args.platform, "--network", "none",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
            "--mount", f"type=bind,src={source},dst=/src,readonly",
            "--mount", f"type=bind,src={inputs},dst=/inputs,readonly",
            "--mount", f"type=bind,src={execution},dst=/out",
            identity, "python3", "-B", "-I", "/src/demo/recipe-portable/inside.py",
            "--recipe", "/inputs/recipe.json", "--output", "/out",
            "--hardware-profile", args.hardware_profile, "--engine", str(args.engine),
            "--pin-mapping", args.pin_mapping, "--writable-mask", args.writable_mask,
            "--expected-architecture", args.platform.split("/")[1]]
        if args.candidate:
            command += ["--candidate", "/inputs/candidate.hex"]
        receipt["container_network"] = "none"
        receipt["source_mount"] = "read-only git archive of source_commit"
        with (output / "execution.log").open("w") as log:
            result = execute_owned(docker, container_name, command, log, receipt["container_cleanup"])
        receipt["container_exit_code"] = result.returncode
        candidate = inputs / "candidate.hex" if args.candidate else None
        report = verify_result(execution, result.returncode, candidate, expected=requested)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=["linux/arm64", "linux/amd64"], required=True)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hardware-profile", choices=["flex-v3"], required=True)
    parser.add_argument("--engine", type=int, choices=[0, 1], required=True)
    parser.add_argument("--pin-mapping", required=True)
    parser.add_argument("--writable-mask", required=True)
    parser.add_argument("--fresh-runtime", action="store_true", help="rebuild without layer cache")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.exists():
        print("Refusing existing output: " + str(output), file=sys.stderr)
        return 2
    if any(char in str(output) for char in (",", "\n", "\r", '"', "\\")):
        print("Output path contains unsupported mount/Verilog characters", file=sys.stderr)
        return 2
    output.mkdir(parents=True)
    receipt = dict(schema="recipe-portable-execution-v1", status="invalid",
                   started_utc=datetime.now(timezone.utc).isoformat(),
                   requested_platform=args.platform, hardware_profile=args.hardware_profile,
                   engine=args.engine, pin_mapping=args.pin_mapping, writable_mask=args.writable_mask,
                   host=dict(system=platform.system(), machine=platform.machine(), python=platform.python_version()),
                   limits=["Local container RTL recipe qualification only; no complete Linux, board or silicon claim.",
                           "An emulated architecture is not a separate physical computer or human user study.",
                           "Receipt hashes record consistency and provenance, not cryptographic authenticity."])
    try:
        if checked(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT):
            raise ValueError("Commit tracked changes before running; execution uses a clean committed checkout")
        check_recipe_source(ROOT)
        for leaf in ("run.py", "inside.py", "Dockerfile"):
            checked(["git", "ls-files", "--error-unmatch", "demo/recipe-portable/" + leaf], cwd=ROOT)
        receipt["source_commit"] = checked(["git", "rev-parse", "HEAD"], cwd=ROOT)
        receipt["source_tree"] = checked(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT)
        inputs = output / "inputs"
        inputs.mkdir()
        (inputs / "recipe.json").write_bytes(args.recipe.read_bytes())
        if args.candidate:
            (inputs / "candidate.hex").write_bytes(args.candidate.read_bytes())
        receipt["input_sha256"] = {p.name: sha(p) for p in inputs.iterdir()}
        requested = validate_inputs(inputs, args)
        receipt.update(requested)
        docker = local_docker()
        server = docker_server(docker)
        receipt["docker_server"] = server
        receipt["docker_endpoint_kind"] = docker[2].split(":", 1)[0]
        receipt["execution_mode"] = ("same-architecture local container" if server["Arch"] == args.platform.split("/")[1]
                                     else "cross-architecture emulated local container")
        identity = prepare_runtime(docker, args, output, receipt)
        report = run_qualification(docker, args, output, inputs, identity, requested, receipt)
        execution = output / "execution"
        if {p.name: sha(p) for p in inputs.iterdir()} != receipt["input_sha256"]:
            raise ValueError("Captured inputs changed during execution")
        runtime_tools = json.loads((execution / "runtime-tools.json").read_text())
        if runtime_tools.get("package_architecture") != args.platform.split("/")[1]:
            raise ValueError("Observed tool architecture differs from requested platform")
        receipt["status"] = report["status"]
        receipt["passed_cases"], receipt["failed_cases"] = report["passed_cases"], report["failed_cases"]
        receipt["qualification_report_sha256"] = sha(execution / "qualification/report.json")
        receipt["runtime_tools_sha256"] = sha(execution / "runtime-tools.json")
        code = 0 if report["status"] == "qualified" else 1
    except (Exception, KeyboardInterrupt) as error:
        receipt["reason"] = str(error) or type(error).__name__
        code = 2
    receipt["finished_utc"] = datetime.now(timezone.utc).isoformat()
    save(output / "receipt.json", receipt)
    summary = {"status": receipt["status"], "receipt": str(output / "receipt.json")}
    if "reason" in receipt:
        summary["reason"] = receipt["reason"]
    print(json.dumps(summary))
    return code


if __name__ == "__main__":
    sys.exit(main())
