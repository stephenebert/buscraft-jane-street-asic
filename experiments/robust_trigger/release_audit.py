#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check exported six-demo reviewer package provenance and preserved evidence.

This does not execute hardware or create simulation evidence. It verifies the
existing fresh executions, source checkout, receipts, relative links and raw
trace equality against the preceding five-demo release.
"""
import argparse
import hashlib
import importlib.util
import json
from html.parser import HTMLParser
from pathlib import Path
import subprocess
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def read(path):
    return json.loads(Path(path).read_text())

def command(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids = [], set()
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])
        if tag in ("script", "img") and "src" in attrs:
            self.links.append(attrs["src"])

def link_audit(result):
    documents, checked = {}, []
    for page in result.rglob("*.html"):
        parser = Links(); parser.feed(page.read_text()); documents[page.resolve()] = parser
    for path, parser in documents.items():
        for href in parser.links:
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            target = (path.parent / unquote(url.path)).resolve() if url.path else path
            require(target.is_relative_to(result.parent.resolve()), "local link leaves export package: " + href)
            require(target.exists(), "missing local link from " + str(path) + ": " + href)
            if target.is_dir():
                target = target / "index.html"
                require(target.is_file(), "local directory has no index: " + href)
            if url.fragment and target in documents:
                require(unquote(url.fragment) in documents[target].ids, "missing local anchor: " + href)
            checked.append(dict(page=str(path.relative_to(result)), href=href,
                                target=str(target.relative_to(result.parent))))
    return checked

def audit(package, previous):
    package, previous = Path(package).resolve(), Path(previous).resolve()
    result, source = package / "result", package / "source"
    report = read(result / "report.json")
    require(report["status"] == "complete" and report["sources_unchanged"] is True, "reviewer package incomplete")
    require(set(report["demos"]) == {"robust_trigger", "mcp23017_autonomous", "mcp23017", "eeprom", "spi", "uart"},
            "wrong application inventory")
    require(all(v["exit_code"] == 0 for v in report["commands"].values()), "a reviewer command failed")
    for record in report["commands"].values():
        require(sha(result / record["log"]) == record["log_sha256"], "reviewer command log changed")
    for name, digest in report["artifacts"].items():
        require(sha(result / name) == digest, "aggregate artifact changed: " + name)
    revision = command(source, "rev-parse", "HEAD")
    require(revision == report["revision"], "reviewer revision differs from checkout")
    require(command(source, "status", "--porcelain") == "", "reviewer checkout is dirty")
    require(command(source, "rev-parse", "--is-shallow-repository") == "false", "reviewer checkout lacks full history")
    source_manifest = read(result / "source-manifest.json")
    paths = command(source, "ls-files").splitlines()
    require(set(source_manifest) == set(paths), "tracked source inventory changed")
    for name, expected in source_manifest.items():
        require(sha(source / name) == expected, "reviewer committed source changed: " + name)
    configs = read(package / "container-config.json")
    images = read(package / "container-image.json")
    require(len(configs) == len(images) == 1, "ambiguous runtime")
    config, image = configs[0], images[0]
    require(config["Image"] == image["Id"] == report["environment"]["image_id"], "package image binding changed")
    require(config["HostConfig"]["NetworkMode"] == "none" and config["HostConfig"]["ReadonlyRootfs"] is True,
            "package runtime was not offline/read-only")
    final = read(package / "container-final.json")[0]
    require(final["Id"] == config["Id"] and final["State"]["ExitCode"] == 0 and final["State"]["Running"] is False,
            "reviewer container did not complete cleanly")
    spec = importlib.util.spec_from_file_location("independent_review_adapter", HERE / "reviewer_audit.py")
    adapter = importlib.util.module_from_spec(spec); spec.loader.exec_module(adapter)
    native = adapter.audit_native(result / "robust-trigger")
    require(native == read(result / "robust-trigger/audit.json"), "saved fresh native audit differs from independent rerun")
    qualification = adapter.audit_qualification(result / "robust-trigger/qualification")
    require(qualification == read(result / "robust-trigger/qualification/audit.json"), "saved fresh qualification audit differs")
    traces = [p for p in previous.rglob("*") if p.is_file() and
              (p.suffix in (".jsonl", ".csv") or p.name == "observations.json" or
               (p.suffix == ".json" and p.parent.name == "traces" and p.parent.parent.name == "eeprom"))]
    require(len(traces) == 59, "preceding reviewer raw-trace inventory changed")
    identical = {}
    for path in traces:
        name = path.relative_to(previous)
        require(sha(path) == sha(result / name), "legacy raw trace differs: " + str(name))
        identical[str(name)] = sha(path)
    links = link_audit(result)
    return dict(schema="robust-trigger-reviewer-export-independent-audit-v1", status="passed", revision=revision,
                tracked_source_files=len(paths), runtime_image=image["Id"], qualification_cases=112, native_cases=84,
                independently_decoded_native_reads=native["decoded_register_reads"], legacy_trace_files=59,
                legacy_trace_files_include_negative_control_fixtures=True, legacy_trace_sha256=identical,
                local_links=len(links), checked_links=links, auditor_sha256=sha(__file__),
                artifact_sha256={"result/report.json": sha(result / "report.json"),
                    "result/source-manifest.json": sha(result / "source-manifest.json"),
                    "container-config.json": sha(package / "container-config.json"),
                    "container-image.json": sha(package / "container-image.json"),
                    "container-final.json": sha(package / "container-final.json"),
                    "result/robust-trigger/audit.json": sha(result / "robust-trigger/audit.json"),
                    "result/robust-trigger/qualification/audit.json": sha(result / "robust-trigger/qualification/audit.json")},
                limitations=["Audits existing digital evidence; does not generate new hardware, SDF, analog or silicon results.",
                             "The 59 retained legacy trace files include corruption controls, not 59 distinct new experiments."])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "refusing to overwrite release audit")
    report = audit(args.package, args.previous)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "qualification_cases", "native_cases", "legacy_trace_files", "local_links")}))

if __name__ == "__main__":
    main()
