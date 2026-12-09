#!/usr/bin/env python3
"""Check the removable connector plan against the frozen logical harness.

Checks logical coverage and all 16 disconnect states; not an electrical model,
connector qualification, powered hot-plug rating or physical measurement.
"""
import argparse
import copy
import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIRING = ROOT / "demo/eeprom-bringup/wiring.json"
PLAN = ROOT / "hardware/eeprom-fixture/connectors.json"


def canonical(value):
    return json.dumps(value, sort_keys=True)


def check(plan, wiring):
    errors = []
    def require(ok, message):
        if not ok:
            errors.append(message)

    require(plan["based_on"]["sha256"] == hashlib.sha256(WIRING.read_bytes()).hexdigest(),
            "logical harness source identity")
    expected = {r: [] for r in ("host", "fpga", "recorder", "controller")}
    grounds = []
    for net in wiring["nets"]:
        for endpoint in net["endpoints"]:
            if net["kind"] == "ground":
                grounds.append(canonical(endpoint))
            else:
                expected[endpoint["device"]].append(canonical([net["name"], endpoint]))
    require(sorted(map(canonical, plan["grounds"])) == sorted(grounds),
            "separate fixed ground endpoints")
    roles = [c["role"] for c in plan["connectors"]]
    require(sorted(roles) == sorted(expected), "one connector per role")
    require(len({c["positions"] for c in plan["connectors"]}) == 4,
            "role-distinct connector sizes")
    all_contacts = []
    for connector in plan["connectors"]:
        role = connector["role"]
        size = connector["positions"]
        contacts = connector["contacts"]
        require(connector["rows"] == 2, f"{role}: standard two-row D-sub")
        require(size == {"host":37, "fpga":25, "recorder":15, "controller":9}.get(role),
                f"{role}: specified connector size")
        require(connector["board_half"] == f"BRKEAD{size}F-R" and
                connector["harness_half"] == f"BRKEAD{size}M-T",
                f"{role}: complementary enclosed halves/hardware")
        actual = [canonical([c["net"], c["board_endpoint"]]) for c in contacts]
        require(sorted(actual) == sorted(expected.get(role, [])), f"{role}: exact endpoint coverage")
        pins = [c["pin"] for c in contacts]
        require(len(pins) == len(set(pins)) and all(1 <= p <= size for p in pins),
                f"{role}: unique valid contact positions")
        require(sorted(connector["unused_pins"]) == sorted(set(range(1,size+1))-set(pins)),
                f"{role}: unused contacts")
        require(connector["shell"] == "unconnected; not a ground conductor", f"{role}: shell rule")
        all_contacts.extend((role, c) for c in contacts)
    require(plan["resistors"] == [
        {"id":"R_SDA", "ohms":4700, "side":"harness", "net_a":"pullup_3v3", "net_b":"sda"},
        {"id":"R_SCL", "ohms":4700, "side":"harness", "net_a":"pullup_3v3", "net_b":"scl"},
        {"id":"R_RESET", "ohms":10000, "side":"fpga", "net_a":"reset_n", "net_b":"ground"},
    ], "resistor identity and disconnect-side placement")
    require(all(plan["operating_contract"].get(k) is True for k in (
        "separate_fixed_ground", "all_four_signals_isolated_for_power_or_programming",
        "mate_signals_only_all_boards_powered_and_images_idle", "no_individual_live_wire_moves")),
        "operating contract")
    if errors:
        return {"passed":False, "errors":errors}

    # Conductive signal paths only. Common ground is deliberately permanent;
    # resistors are separately placement-checked, not treated as ideal shorts.
    state_checks = []
    role_order = sorted(expected)
    for values in itertools.product((False, True), repeat=4):
        connected = dict(zip(role_order, values))
        graph = {}
        for role, contact in all_contacts:
            board = (role, contact["pin"])
            harness = ("harness", contact["net"])
            graph.setdefault(board, set())
            graph.setdefault(harness, set())
            if connected[role]:
                graph[board].add(harness)
                graph[harness].add(board)
        for role, contact in all_contacts:
            start = (role, contact["pin"])
            seen = {start}
            pending = [start]
            while pending:
                for nxt in graph[pending.pop()] - seen:
                    seen.add(nxt)
                    pending.append(nxt)
            if not connected[role] and seen != {start}:
                raise AssertionError("Disconnected board retains a signal path")
            if connected[role]:
                expected_nodes = {(other_role, other["pin"]) for other_role,other in all_contacts
                                  if connected[other_role] and other["net"] == contact["net"]}
                actual_nodes = {node for node in seen if node[0] != "harness"}
                if expected_nodes != actual_nodes:
                    raise AssertionError("Connected net splits or merges unrelated signals")
        state_checks.append({"connected":connected, "signal_paths_match":True})
    return {"passed":True, "errors":[], "disconnect_states":state_checks,
            "contacts":{c["role"]:len(c["contacts"]) for c in plan["connectors"]},
            "fixed_ground_endpoints":len(grounds), "resistor_placements":3}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args=parser.parse_args()
    plan=json.loads(PLAN.read_text())
    wiring=json.loads(WIRING.read_text())
    report=check(plan,wiring)
    controls=[]
    for mutation in ("omit_host_pullup", "move_reset_resistor", "omit_ground", "duplicate_pin",
                     "swap_recorder_channels", "use_vga", "drop_probe"):
        altered=copy.deepcopy(plan)
        by_role={c["role"]:c for c in altered["connectors"]}
        if mutation == "omit_host_pullup": by_role["host"]["contacts"].pop()
        elif mutation == "move_reset_resistor": altered["resistors"][2]["side"]="harness"
        elif mutation == "omit_ground": altered["grounds"].pop()
        elif mutation == "duplicate_pin": by_role["host"]["contacts"][1]["pin"]=1
        elif mutation == "swap_recorder_channels":
            by_role["recorder"]["contacts"][0]["net"]="scl"
            by_role["recorder"]["contacts"][1]["net"]="sda"
        elif mutation == "use_vga": by_role["recorder"]["rows"]=3
        elif mutation == "drop_probe": by_role["host"]["contacts"]=[c for c in by_role["host"]["contacts"] if c["net"]!="clock_probe"]
        outcome=check(altered,wiring)
        controls.append({"mutation":mutation,"rejected":not outcome["passed"],"reasons":outcome["errors"]})
    report.update({"schema":"eeprom-fixture-connectors-check-v1", "negative_controls":controls,
        "inputs_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (PLAN,WIRING,Path(__file__))},
        "physical_measurement":False,
        "limits":["Logical endpoint/placement consistency only; no geometry, copper, analog, connector-rating or hardware validation.",
                  "All 16 connector states are topology checks, not authorization to operate with arbitrary subsets powered.",
                  "Conductive graph excludes intentionally common ground and resistor impedance; it is not a leakage or fault-current model."]})
    report["passed"]=report["passed"] and all(c["rejected"] for c in controls)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x") as stream:json.dump(report,stream,indent=2);stream.write("\n")
    print(json.dumps({"passed":report["passed"],"disconnect_states":len(report.get("disconnect_states",[])),
                      "negative_controls_rejected":sum(c["rejected"] for c in controls)}))
    raise SystemExit(0 if report["passed"] else 1)


if __name__=="__main__":
    main()
