#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Create a short offline presentation from freshly validated MCP evidence.

This is recorded evidence, not another simulation or a physical demonstration.
Generation fails if the underlying run, its independent audit or source binding
is missing. Timing and outcome values come from those files, not a demo fixture.
"""
import argparse
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
VALIDATOR = ROOT / "demo/mcp23017-effect/build_page.py"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def validate(mcp_result):
    """Reuse the complete historical viewer checks, then bind current sources."""
    mcp_result = Path(mcp_result).resolve()
    audit_path = mcp_result.parent / "mcp23017-audit/audit.json"
    spec = importlib.util.spec_from_file_location("judge_mcp_evidence_validator", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = module.validate(mcp_result, audit_path)
    require("Fixed phase 20MHz core and 100cycle controller half-period; analog timing and arbitrary phase untested."
            in data["report"]["limits"], "Recorded clock assumptions changed")
    for name, checksum in data["report"]["input_sha256"].items():
        source = (ROOT / name).resolve()
        require(ROOT in source.parents and source.is_file() and sha(source) == checksum,
                "Recorded source differs from this checkout: " + name)
    return data


def extract(data):
    rows = {row["spec"]["id"]: row for row in data["rows"]}
    selected = {}
    for driver in ("old", "fixed"):
        name = driver + "_read_clears_irq_paired_500"
        trace = data["traces"][name]
        response = next(r for r in trace["responses"] if r["effect_divergent"])
        grant = response["grant"]
        edge = next(e for e in trace["effect_edges"] if e["grant"]["identifier"] == grant["identifier"])
        physical = next(e for e in trace["irq_edges"] if e["level"] == 1 and e["cycle"] >= edge["cycle"])
        index = trace["responses"].index(response) // 2
        request = trace["transfers"][index]["request"]
        candidates = dict(response["proposal"]["candidates"])
        selected[driver] = dict(
            id=name, trace_path=rows[name]["trace"], final=rows[name]["final"],
            request=request, candidates=candidates,
            proposal_cycle=response["proposal"]["cycle"], grant_cycle=grant["cycle"],
            launch_cycle=response["launch_cycle"], boundary_cycle=edge["cycle"],
            clear_cycle=physical["cycle"], latency_cycles=physical["cycle"] - edge["cycle"],
            pin_changes=trace["pin_changes"],
        )
    ordinary = {driver: rows[driver + "_read_clears_irq_fixed_0"]["final"] for driver in ("old", "fixed")}
    for driver in ordinary:
        keys = ("delivered", "after_dump_irq", "irq_pending", "reads")
        require(all(ordinary[driver][key] == selected[driver]["final"][key] for key in keys),
                "Ordinary comparator no longer matches; rewrite the presentation")
    old, fixed = selected["old"], selected["fixed"]
    require(old["request"]["phase"] == "dump" and fixed["request"]["phase"] == "handler",
            "The diagnostic/legitimate-handler contrast changed")
    require(old["final"]["delivered"] == 0 and fixed["final"]["delivered"] == 1,
            "The demonstrated old/fixed outcome changed; rewrite the presentation")
    mock = rows["old_nonclearing_mock_paired_500"]["final"]
    stale = data["traces"]["stale_effect_rejected"]
    last = stale["responses"][-1]
    require("launch_cycle" not in last and "grant" not in last and stale["rejection"],
            "Stale choice did not fail before launch")
    return dict(
        schema="judge-walkthrough-evidence-v1", clock_hz=20_000_000,
        cases=len(rows), acceptance_checks=len(data["report"]["checks"]),
        program_words=data["report"]["firmware"]["word_count"],
        rejected_mutations=len(data["audit"]["mutations"]),
        selected=selected, ordinary=ordinary, mock=mock,
        stale=dict(id="stale_effect_rejected", trace_path=rows["stale_effect_rejected"]["trace"],
                   proposal_cycle=last["proposal"]["cycle"], reason=stale["rejection"],
                   response_launched=False, final=stale["native_final"]),
        comparative_advantage_established=data["report"]["comparative_advantage_established"],
    )


def chapters(evidence):
    old, fixed = evidence["selected"]["old"], evidence["selected"]["fixed"]
    byte = old["candidates"]["read_clears_irq"]["response"]
    latency_ns = old["latency_cycles"] * 1_000_000_000 // evidence["clock_hz"]
    return [
        dict(start=0, end=17, title="A diagnostic read loses an event", role="The real software problem",
             caption="A historical Linux diagnostic dump reads the MCP23017 interrupt-capture register before its queued handler runs. Reading that register can consume the pending interrupt. This example executes authentic isolated C functions with explicit shims."),
        dict(start=17, end=36, title="Same reply. Different effect.", role="Host software compares interpretations",
             caption=f"At INTCAPA, both interpretations propose 0x{byte:02X}. The faithful model clears the interrupt; the deliberately incomplete mock preserves it. Host software spots the effect disagreement while the programmable chip holds before the reply."),
        dict(start=36, end=57, title="Select, then continue at the pins", role="Firmware applies the selected effect",
             caption=f"The recorded choice selects faithful behavior. Host software stages the policy before launch. The {evidence['program_words']}-word program sends the byte and clears the IRQ pin {old['latency_cycles']} clocks ({latency_ns} nanoseconds) after its final data-bit falling edge. The plot uses recorded pin changes."),
        dict(start=57, end=76, title="The upstream fix changes the context", role="Check the driver result",
             caption=f"With the old diagnostic range, the handler delivers {old['final']['delivered']} notifications. The upstream fix skips the destructive dump read; normal service delivers {fixed['final']['delivered']}. Its legitimate capture read still produces an effect disagreement. A breakpoint exposes a consequence; it does not by itself identify a bug."),
        dict(start=76, end=92, title="An old choice must not escape", role="Host software refuses a stale proposal",
             caption="A separate control changes the input during the hold. Even though the proposed byte is unchanged, the old effect authorization is refused before response launch. This control aborts; it does not demonstrate recovery. Selection in all these tests is scripted."),
        dict(start=92, end=108, title="Evidence and limits", role="Evidence and scope",
             caption=f"The fresh run contains {evidence['cases']} cases and {evidence['acceptance_checks']} application checks. A capable ordinary callback also reproduces the old and fixed outcomes. The contribution is an inspectable effect-aware peripheral breakpoint on a programmable pin engine. This is digital simulation, not tested silicon or a demonstrated productivity advantage."),
    ]


def timestamp(seconds):
    return f"00:{seconds // 60:02}:{seconds % 60:02}.000"


def captions(items):
    return "WEBVTT\n\n" + "\n\n".join(
        f"{index + 1}\n{timestamp(item['start'])} --> {timestamp(item['end'])}\n{item['caption']}"
        for index, item in enumerate(items)) + "\n"


def document(payload, links):
    template = (HERE / "template.html").read_text()
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    static = "\n".join(f"<li><strong>{html.escape(c['title'])}</strong><p>{html.escape(c['caption'])}</p></li>"
                        for c in payload["chapters"])
    evidence_links = "\n".join(f'  <li><a href="{html.escape(url, quote=True)}">{html.escape(label)}</a></li>'
                                for label, url in links)
    return (template.replace("__STYLE__", (HERE / "style.css").read_text())
            .replace("__SCRIPT__", (HERE / "player.js").read_text())
            .replace("__PAYLOAD__", encoded).replace("__LINKS__", evidence_links)
            .replace("__TRANSCRIPT__", static))


def prepare(output_dir, mcp_result_dir):
    """Reconstruct every output byte from validated evidence without writing."""
    output, mcp = Path(output_dir).resolve(), Path(mcp_result_dir).resolve()
    data = validate(mcp)
    evidence = extract(data)
    payload = dict(evidence=evidence, chapters=chapters(evidence), duration_seconds=108)
    relative = lambda path: quote(os.path.relpath(path, output), safe="/.")
    links = [("Full recorded application", relative(mcp / "index.html")),
             ("Integration report", relative(mcp / "report.json")),
             ("Independent receipt audit", relative(data["audit_path"])),
             ("Exact firmware", relative(mcp / "firmware.json")),
             ("Old trace", relative(mcp / evidence["selected"]["old"]["trace_path"])),
             ("Fixed trace", relative(mcp / evidence["selected"]["fixed"]["trace_path"])),
             ("Stale control", relative(mcp / evidence["stale"]["trace_path"])),
             ("Presentation data", "evidence.json"), ("Captions", "captions.vtt")]
    files = {"index.html": document(payload, links),
             "evidence.json": json.dumps(payload, indent=2, sort_keys=True) + "\n",
             "captions.vtt": captions(payload["chapters"])}
    sources = ["build_page.py", "template.html", "style.css", "player.js"]
    receipt = dict(schema="judge-walkthrough-receipt-v1", status="generated_from_validated_evidence",
        duration_seconds=108, cases=evidence["cases"], acceptance_checks=evidence["acceptance_checks"],
        report_sha256=sha(mcp / "report.json"), audit_sha256=sha(data["audit_path"]),
        source_sha256={"demo/judge_walkthrough/" + name: sha(HERE / name) for name in sources},
        validator_sha256=sha(VALIDATOR), experiment_source_sha256=data["report"]["input_sha256"],
        artifact_sha256={name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in files.items()},
        scope="A presentation of source-bound recorded digital evidence; no new execution, physical test or comparative advantage.")
    return files, receipt


def generate(output_dir, mcp_result_dir):
    output = Path(output_dir).resolve()
    require(not output.exists(), "Choose a fresh walkthrough output directory")
    files, receipt = prepare(output, mcp_result_dir)
    output.mkdir(parents=True, exist_ok=False)
    for name, text in files.items():
        (output / name).write_text(text, encoding="utf-8")
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return receipt


def audit(output_dir, mcp_result_dir):
    """Recheck raw/source evidence and exact generated bytes without writing."""
    output = Path(output_dir).resolve()
    files, receipt = prepare(output, mcp_result_dir)
    for name, text in files.items():
        require((output / name).read_bytes() == text.encode("utf-8"),
                "Walkthrough differs from freshly reconstructed evidence: " + name)
    require(read(output / "receipt.json") == receipt,
            "Walkthrough receipt differs from its validated evidence and source")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mcp-result", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = generate(args.output, args.mcp_result)
    except (ValueError, KeyError, OSError, TypeError, StopIteration) as error:
        parser.exit(1, "Cannot generate judge walkthrough: " + str(error) + "\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
