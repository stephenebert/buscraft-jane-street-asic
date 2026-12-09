#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independently re-audit a fresh recipe reviewer chapter and its presentation.

The intended recipes below are external acceptance requirements. The unchanged
wire oracle reconstructs every verdict from raw public-port CSV; the launcher's
claimed status is never used as its own functional oracle.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.audit import audit, SOURCE_PATHS, PINNED, regular, require, sha, read, route_contract

HERE = "experiments/recipe_preflight/"
SOURCE_NAMES = (*SOURCE_PATHS, HERE + "adaptation_tasks.json", HERE + "reviewer.py",
                HERE + "reviewer_audit.py", HERE + "viewer.py")
FROZEN = dict(PINNED, **{
    HERE + "adaptation_tasks.json": "d0a50d981b265f1ee02144b37bae97aaa674857cd7c6ab7a66b4c29d4ffeccf3",
    HERE + "audit.py": "4e9171d1025fcfee04920afa3e1ad280a724d6c325b78775afda3e74443bc12a",
    HERE + "runner.py": "3d55d4c1449f19c061ed0a274452360eb23c3408366b1da3d5258347f73d2eb9",
    HERE + "stimulus.py": "a007016a81bf21fbdc34a3d58250aa591cb0acb77022896a70aa921ccba245e6",
    "experiments/robust_trigger/program.py": "1d21251834313cff74a41af0066395ca858efffee79c8f062fdcd9ca855f032c",
})
RECIPES = {
    "T1": dict(address=118, pointer=247, data_byte=0, fall_in_byte=1),
    "T2": dict(address=119, pointer=247, data_byte=1, fall_in_byte=8),
    "T3": dict(address=8, pointer=0, data_byte=0, fall_in_byte=8),
    "T4": dict(address=42, pointer=255, data_byte=1, fall_in_byte=1),
    "calibration": dict(address=32, pointer=14, data_byte=1, fall_in_byte=3),
}
ORDER = (*RECIPES, "external_repaired", "original_short_read", "wrong_pointer")
NEGATIVE = {"original_short_read": 24, "wrong_pointer": 66}
HEX_DIGESTS = {
    "calibration": "756ddfdf63f3590d97e638acf3086c1479fe54e3c63467d67714f14fd3a0d17c",
    "original_short_read": "b0c256861e27ef0450cbe97eca9841dd061805f288c83dbab0daa427ee7b99cc",
    "wrong_pointer": "bec503647d37f39f4e641c59b17988449e535726ea6bcb992dd18c00aadc89a2",
}


def runtime(directory):
    binding = read(regular(directory, "runtime-binding.json"))
    require(binding["mode"] == "existing_readonly_reviewer_container" and
            binding["source_container_path"] == "/work", "unknown reviewer execution mode")
    require(binding["config_sha256"] == sha(regular(directory, "container-config.json")), "runtime config digest differs")
    path = PurePosixPath(binding["output_container_path"])
    require(path.is_absolute() and ".." not in path.parts and
            str(path).startswith("/work/build/reviewer-output/result/"), "unbound output container path")
    configs = read(directory / "container-config.json")
    require(type(configs) is list and len(configs) == 1, "ambiguous container configuration")
    config, image, identity = configs[0], read(regular(directory, "image.json")), read(regular(directory, "runtime.json"))
    require(image["Os"] == identity["Os"] == "linux" and image["Architecture"] == identity["Architecture"] == "arm64",
            "wrong runtime platform")
    require(config["Image"] == image["Id"] == identity["Id"] == binding["image_id"] and image["Id"].startswith("sha256:") and
            identity["Created"] == image["Created"], "runtime image identity differs")
    require(config["HostConfig"]["NetworkMode"] == "none" and config["HostConfig"]["ReadonlyRootfs"] is True,
            "runtime is not offline and read-only")
    mounts = {m["Destination"]: m for m in config["Mounts"]}
    require(mounts["/work"]["Type"] == "bind" and mounts["/work"]["RW"] is False,
            "source is not a read-only bind mount")
    require(mounts["/work/build/reviewer-output"]["RW"] is True, "output mount is not writable")
    protected = mounts.get("/work/build/reviewer-output/source")
    require(protected and protected["RW"] is False and protected["Source"] == mounts["/work"]["Source"],
            "nested source checkout is not protected")
    return str(path), image["Id"]


def source_binding(directory):
    manifest = read(regular(directory, "source-manifest.json"))
    require(set(manifest) == set(SOURCE_NAMES), "chapter source inventory differs")
    for name, digest in manifest.items():
        require(sha(regular(directory, "source/" + name)) == digest == sha(ROOT / name),
                "chapter source differs: " + name)
        if name in FROZEN:
            require(digest == FROZEN[name], "frozen checker source differs: " + name)
    return manifest


def check_controls(directory, work):
    for name, module, pointer in (("original_short_read", "experiments.robust_trigger.program", 14),
                                   ("wrong_pointer", "experiments.transaction_lifetime.program", 15)):
        prefix = "controls/" + name
        command = read(regular(directory, prefix + "-command.json"))
        code = ("import json,sys;sys.path.insert(0,sys.argv[1]);from " + module +
                " import firmware;print(json.dumps(firmware(json.loads(sys.argv[2])).words))")
        expected = dict(RECIPES["calibration"], pointer=pointer, id="user", output_pin=2, output_level=1)
        require(len(command) == 7 and command[1:6] == ["-B", "-I", "-c", code, work + "/source"] and
                json.loads(command[6]) == expected, "control compiler invocation differs: " + name)
        words = read(regular(directory, prefix + "-compiler.log"))
        require(type(words) is list and all(type(w) is int and 0 <= w <= 65535 for w in words), "invalid control words")
        require(regular(directory, prefix + ".hex").read_text() == "".join(f"{w:04x}\n" for w in words) and
                sha(directory / (prefix + ".hex")) == HEX_DIGESTS[name], "control image differs: " + name)


def audit_runs(directory, work, manifest, hardware_profile="legacy-v1", engine=0, **routing):
    requests = read(regular(directory, "requests.json"))
    launches = read(regular(directory, "launches.json"))
    require([r["id"] for r in requests] == list(ORDER) == [r["id"] for r in launches], "missing, duplicated or reordered request")
    require({p.name for p in (directory / "runs").iterdir()} == set(ORDER), "unexpected run inventory")
    reports = []
    for request, launch in zip(requests, launches):
        name = request["id"]
        intended = RECIPES.get(name, RECIPES["calibration"])
        status, code = ("rejected", 1) if name in NEGATIVE else ("qualified", 0)
        origin = "compiled" if name in RECIPES else "external_hex"
        require(request["recipe"] == intended == read(regular(directory, "requests/" + name + ".json")) and
                request["expected_status"] == status and request["origin"] == origin, "externally intended request differs: " + name)
        expected = ["-B", "/work/" + HERE + "runner.py", "--recipe", work + "/requests/" + name + ".json",
                    "--output", work + "/runs/" + name, "--hardware-profile", hardware_profile, "--engine", str(engine)]
        if routing:
            expected += ["--pin-mapping", ",".join(map(str, routing["pin_mapping"])), "--writable-mask", str(routing["writable_mask"])]
        if origin == "external_hex":
            candidate = "/runs/calibration/candidate.hex" if name == "external_repaired" else "/controls/" + name + ".hex"
            expected += ["--candidate", work + candidate]
            require(regular(directory, "runs/" + name + "/candidate-input.hex").read_bytes() ==
                    regular(directory, candidate.lstrip("/")).read_bytes(), "external candidate differs: " + name)
        require(launch["argv"][1:] == expected and launch["returncode"] == launch["expected_returncode"] == code,
                "checker invocation or exit differs: " + name)
        packet = directory / "runs" / name
        require(not (packet / "invalid.json").exists(), "invalid evidence cannot count as rejection")
        fresh = audit(packet, intended, hardware_profile, engine, **routing)
        require(fresh == read(regular(directory, "runs/" + name + "/report.json")) and
                fresh == read(regular(directory, name + "-launcher.log")), "saved verdict differs from fresh raw audit: " + name)
        require(fresh["status"] == status and fresh["cases_total"] == 120 and
                fresh["failed_cases"] == NEGATIVE.get(name, 0), "unexpected checker coverage/outcome: " + name)
        require(fresh["execution_path"] == work + "/runs/" + name and
                all(manifest[key] == digest for key, digest in fresh["source_sha256"].items()), "run source/execution differs: " + name)
        if status == "qualified":
            require(regular(directory, "runs/" + name + "/qualified.hex").read_bytes() == (packet / "candidate.hex").read_bytes(),
                    "qualified image differs: " + name)
        else:
            require(not (packet / "qualified.hex").exists() and not (packet / "qualified.hex").is_symlink(),
                    "rejected candidate was issued qualified HEX: " + name)
        if name in HEX_DIGESTS:
            require(fresh["candidate_sha256"] == HEX_DIGESTS[name], "preserved candidate image differs: " + name)
        reports.append(dict(id=name, recipe=intended, status=status, passed_cases=fresh["passed_cases"],
            failed_cases=fresh["failed_cases"], program_words=fresh["program_words"], candidate_sha256=fresh["candidate_sha256"],
            packet_report_sha256=sha(packet / "report.json"), packet_execution_sha256=sha(packet / "execution.json"),
            failures=[dict(id=c["id"], reasons=c["requirement_failures"]) for c in fresh["cases"] if c["status"] == "rejected"]))
    require(reports[4]["candidate_sha256"] == reports[5]["candidate_sha256"], "external corrected image differs from calibration")
    return reports


def audit_release(directory, check_viewer=True):
    directory = Path(directory).resolve()
    hardware = read(regular(directory, "hardware.json"))
    hardware_profile, engine = hardware["hardware_profile"], hardware["engine"]
    routing = route_contract(hardware_profile, engine, hardware.get("pin_mapping"), hardware.get("writable_mask"))
    require(hardware == dict(hardware_profile=hardware_profile, engine=engine, **routing), "invalid hardware identity")
    work, image = runtime(directory)
    manifest = source_binding(directory)
    check_controls(directory, work)
    reports = audit_runs(directory, work, manifest, hardware_profile, engine, **routing)
    execution = read(regular(directory, "execution.json"))
    require(execution == dict(status="complete", source_unchanged=True, run_ids=list(ORDER), cases_per_run=120,
            simulated_cases=960, requests_sha256=sha(directory / "requests.json"),
            launches_sha256=sha(directory / "launches.json")), "chapter execution differs")
    # Bind the complete retained packet, including each raw CSV and simulator
    # executable, while keeping the final receipts out of their own hashes.
    excluded = {"audit.json", "report.json", "viewer.json", "index.html"}
    artifacts = sorted(path.relative_to(directory).as_posix() for path in directory.rglob("*")
                       if path.is_file() and path.relative_to(directory).as_posix() not in excluded)
    result = dict(hardware_profile=hardware_profile, engine=engine, **routing, schema="recipe-preflight-reviewer-v1", status="passed", qualified_recipes=5,
        adaptation_recipes=4, negative_controls_rejected=2, external_candidate_qualified=True,
        simulated_cases=960, qualified_cases=720, correctly_rejected_candidate_cases=90,
        cases_in_negative_controls=240, runs=reports, runtime_image_id=image,
        source_sha256=manifest, auditor_sha256=sha(__file__), observer_sha256=FROZEN[HERE + "audit.py"],
        artifact_sha256={name: sha(regular(directory, name)) for name in artifacts},
        limits=["Eight freshly simulated candidates, each with 120 specified ideal digital histories.",
                "The four adaptation recipes are published regression examples; the prior AI interface trial is not rerun.",
                "The known 61-word defect and deliberate wrong-pointer control are retained failures, not new discoveries.",
                "Bounded raw-port evidence; no analog, physical silicon, human productivity, novel-method or superiority claim."])
    if (directory / "audit.json").exists():
        require(read(regular(directory, "audit.json")) == result, "saved chapter audit differs from fresh raw audit")
    if check_viewer:
        from experiments.recipe_preflight.viewer import load_evidence, render
        payload = load_evidence(directory)
        require(regular(directory, "index.html").read_text() == render(payload), "viewer differs from recorded evidence")
        receipt = read(regular(directory, "viewer.json"))
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        require(receipt == dict(schema="recipe-preflight-reviewer-view-v1", html_sha256=sha(directory / "index.html"),
                payload_sha256=hashlib.sha256(encoded).hexdigest(), audit_sha256=sha(directory / "audit.json"),
                generator_sha256=manifest[HERE + "viewer.py"], traces=8), "viewer receipt differs")
        result["artifact_sha256"].update({name: sha(regular(directory, name)) for name in ("audit.json", "viewer.json", "index.html")})
        if (directory / "report.json").exists():
            require(read(regular(directory, "report.json")) == result, "release report differs from fresh raw audit")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = audit_release(args.directory)
    print(json.dumps({key: result[key] for key in ("status", "qualified_recipes", "negative_controls_rejected", "simulated_cases")}))


if __name__ == "__main__":
    main()
