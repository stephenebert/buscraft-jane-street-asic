"""Offline board-fact checks against hash-pinned primary ULX3S source files."""

import csv
import hashlib
import io
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_sexpr(text):
    stack, root = [], None
    for token in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', text):
        if token == "(":
            value = []
            if stack:
                stack[-1].append(value)
            else:
                require(root is None, "Multiple KiCad roots")
                root = value
            stack.append(value)
        elif token == ")":
            require(bool(stack), "Unbalanced KiCad close")
            stack.pop()
        else:
            require(bool(stack), "KiCad token outside root")
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    require(not stack and root is not None, "Unbalanced KiCad data")
    return root


def verify_sources(source_dir):
    manifest = json.loads((HERE / "board-sources.json").read_text())
    hashes = {}
    for record in manifest["files"]:
        data = (source_dir / record["path"]).read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        require(actual == record["sha256"] and len(data) == record["bytes"],
                "Board source hash/size mismatch: " + record["path"])
        hashes[record["path"]] = actual
    pcb = parse_sexpr((source_dir / "ulx3s.kicad_pcb").read_text())
    components = {}
    for module in pcb[1:]:
        if not isinstance(module, list) or module[0] != "module":
            continue
        reference = next((x[2] for x in module if isinstance(x, list)
                          and x[:2] == ["fp_text", "reference"]), None)
        pads = {}
        for child in module:
            if isinstance(child, list) and child[0] == "pad":
                net = next((x[2] for x in child if isinstance(x, list) and x[0] == "net"), None)
                if net is not None:
                    pads[child[1]] = net
        if reference:
            components[reference] = pads
    csv_text = (source_dir / "doc/ECP5U85Pinout.csv").read_text()
    rows = list(csv.DictReader(io.StringIO(csv_text[csv_text.index("PAD,Pin/Ball"):])) )
    package = {r["CABGA381"]: r for r in rows if r["CABGA381"] not in ("-", "")}
    pins = json.loads((HERE / "pin-map.json").read_text())["signals"]
    lpf = (source_dir / "doc/constraints/prototype/ulx3s_v316.lpf").read_text()
    checks = []
    for pin in pins:
        signal, ball, net = pin["signal"], pin["ball"], pin["board_net"]
        require(components["U1"][ball].split("/")[-1] == net,
                "FPGA PCB pad mismatch: " + signal)
        row = package[ball]
        require(row["Bank"] == pin["bank"] and row["Pin/Ball Function"] == pin["vendor_pin_function"],
                "Vendor CABGA381 pin/bank mismatch: " + signal)
        if "header" in pin:
            require(components[pin["header"]][str(pin["schematic_female_angled_pin"])].split("/")[-1] == net,
                    "Header PCB pad mismatch: " + signal)
            female = pin["schematic_female_angled_pin"]
            require(pin["male_vertical_pin"] == (female-1 if female % 2 == 0 else female+1),
                    "Header orientation conversion mismatch: " + signal)
        if signal in ("irq_n", "policy"):
            index = net[2:]
            port = net[:2].lower() + "[" + index + "]"
            require(f'LOCATE COMP "{port}" SITE "{ball}";' in lpf,
                    "Primary LPF disagrees with additional MCP pad: " + signal)
        checks.append(dict(signal=signal, ball=ball, net=net, bank=row["Bank"], passed=True))
    require(len(checks) == 32, "Expected32 verified package assignments")
    return dict(revision=manifest["revision"], source_sha256=hashes, checks=checks,
                scope="Pinned board source facts; purchased-board revision, assembly, voltage and continuity unmeasured.")
