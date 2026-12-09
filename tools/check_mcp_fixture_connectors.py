#!/usr/bin/env python3
"""Check the separate MCP connector topology against its frozen logical harness.

This is not an electrical simulation or physical acceptance test. All disconnect
states are checked for connectivity, not approved as powered operating modes.
"""
import argparse
import copy
import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIRING = ROOT / "demo/mcp23017-bringup/wiring.json"
PLAN = ROOT / "hardware/mcp23017-fixture/connectors.json"
SIZES = {"host": (37, 2, "DC", "37"), "fpga": (44, 3, "DB", "44HD"),
         "recorder": (15, 2, "DA", "15"), "controller": (9, 2, "DE", "9")}
COUNTS = {"host": 27, "fpga": 26, "recorder": 8, "controller": 5}
CALIBRATION = {
    "host_contact": 26, "host_gpio": 28, "host_physical_pin": 34,
    "trial_net": "policy", "calibration_net": "clock_probe",
    "remove_from_junction": "POLICY-HARNESS", "add_to_junction": "PROBE",
    "remove_before_add": True, "trial_firmware_requires_restored_wiring": True,
    "calibration_firmware": "mcp_host_probe", "no_live_switching": True,
}


def canonical(value):
    return json.dumps(value, sort_keys=True)


def component(graph, start):
    seen, pending = {start}, [start]
    while pending:
        for node in graph.get(pending.pop(), set()) - seen:
            seen.add(node)
            pending.append(node)
    return seen


def edge(graph, a, b):
    graph.setdefault(a, set()).add(b)
    graph.setdefault(b, set()).add(a)


def check(plan, wiring):
    errors = []

    def require(ok, message):
        if not ok:
            errors.append(message)

    require(plan.get("schema") == "mcp23017-fixture-connectors-v1", "MCP connector schema")
    require(plan.get("based_on") == {
        "path": str(WIRING.relative_to(ROOT)),
        "sha256": hashlib.sha256(WIRING.read_bytes()).hexdigest(),
    }, "logical harness source identity")
    expected = {role: [] for role in SIZES}
    ground_endpoints = []
    for net in wiring["nets"]:
        for endpoint in net["endpoints"]:
            if net["kind"] == "ground":
                ground_endpoints.append(canonical(endpoint))
            else:
                expected[endpoint["device"]].append(canonical([net["name"], endpoint]))
    require(sorted(map(canonical, plan.get("grounds", []))) == sorted(ground_endpoints),
            "separate fixed ground endpoints")
    connectors = plan.get("connectors", [])
    require(sorted(c["role"] for c in connectors) == sorted(SIZES), "one connector per role")
    require(len({c.get("shell_family") for c in connectors}) == 4, "role-distinct shell families")
    contacts, labels, endpoint_labels = [], {}, {}
    for c in connectors:
        role = c["role"]
        if role not in SIZES:
            continue
        size, rows, shell, part = SIZES[role]
        require((c["positions"], c["rows"], c.get("shell_family")) == (size, rows, shell),
                f"{role}: specified size, density and shell family")
        require(c["board_half"] == f"BRKEAD{part}F-R" and
                c["harness_half"] == f"BRKEAD{part}M-T",
                f"{role}: complementary enclosed halves and retention")
        require(len(c["contacts"]) == COUNTS[role], f"{role}: required contact count")
        actual = [canonical([ct["net"], ct["board_endpoint"]]) for ct in c["contacts"]]
        require(sorted(actual) == sorted(expected[role]), f"{role}: exact source endpoint coverage")
        pins = [ct["pin"] for ct in c["contacts"]]
        require(len(pins) == len(set(pins)) and all(1 <= pin <= size for pin in pins),
                f"{role}: unique valid contact positions")
        require(c["unused_pins"] == sorted(set(range(1, size + 1)) - set(pins)),
                f"{role}: unused contacts")
        require(c["shell"] == "unconnected; not a ground conductor", f"{role}: shell rule")
        for ct in c["contacts"]:
            node = f"{role}:{ct['pin']}"
            contacts.append((role, node, ct))
            for prefix in ("h", "b", "e"):
                labels[f"{prefix}:{node}"] = ct["net"]
            endpoint_labels[f"e:{node}"] = ct["net"]
    expected_resistors = [dict(r, side="fpga" if r["id"] in ("R_RESET", "R_POLICY")
                               else "harness") for r in wiring["resistors"]]
    require(plan.get("resistors") == expected_resistors,
            "all five resistor identities and board-side placement")
    require(plan.get("calibration") == CALIBRATION,
            "isolated break-before-connect calibration procedure")
    require(all(plan.get("operating_contract", {}).get(k) is True for k in (
        "separate_fixed_ground", "all_four_signals_isolated_for_power_or_programming",
        "mate_signals_only_all_boards_powered_and_images_idle", "no_individual_live_wire_moves",
        "calibration_rewire_only_unpowered_and_all_signals_isolated")), "operating contract")
    for r in expected_resistors:
        labels[f"r:{r['id']}:a"] = r["net_a"]
        labels[f"r:{r['id']}:b"] = r["net_b"]
    ground_nodes = {"g:host", "g:controller", "g:recorder", "g:fpga:J1", "g:fpga:J2"}
    labels.update({n: "ground" for n in ground_nodes | {"branch:ground"}})
    junctions = plan.get("junctions", [])
    junction_sides = {name: "harness" for name in ("RESET-HARNESS", "PROBE", "SDA", "SCL",
                      "TRIGGER", "DONE", "PULLUP", "IRQ", "POLICY-HARNESS")}
    junction_sides.update({"GROUND-GLOBAL": "fixed", "GROUND-FPGA": "fpga",
                           "RESET-FPGA": "fpga", "POLICY-FPGA": "fpga"})
    require(len(junctions) == 13 and {j["name"] for j in junctions} == set(junction_sides),
            "thirteen named independent fixed junction blocks")
    for j in junctions:
        require(j.get("side") == junction_sides.get(j["name"]), f"{j['name']}: physical placement")
        require(j.get("part") == "WAGO 221-415" and j.get("capacity") == 5 and
                2 <= len(j["members"]) <= 5, f"{j['name']}: one conductor per available clamp")
    groups = junctions + plan.get("direct_wires", [])
    require(len(plan.get("direct_wires", [])) == 20, "twenty direct two-endpoint signals")
    uses = {}
    for group in groups:
        require(len(group["members"]) == len(set(group["members"])),
                "no repeated conductor within a junction or wire")
        if "name" not in group:
            require(len(group["members"]) == 2, "direct wires have two terminals")
        for member in group["members"]:
            require(member in labels, f"known terminal: {member}")
            require(labels.get(member) == group["net"], f"net assignment: {member}")
            uses[member] = uses.get(member, 0) + 1
    required_wired = {f"h:{node}" for _, node, _ in contacts}
    required_wired |= {f"r:{r['id']}:{end}" for r in expected_resistors for end in ("a", "b")}
    required_wired |= ground_nodes | {"branch:ground", "b:fpga:21", "e:fpga:21", "b:fpga:26", "e:fpga:26"}
    require(set(uses) == required_wired, "exact terminal and resistor-lead wiring inventory")
    require(all(count == (2 if node == "branch:ground" else 1) for node, count in uses.items()),
            "one termination per conductor, with one explicit fixed ground branch")
    if errors:
        return {"passed": False, "errors": errors}

    state_checks = []
    for mode in ("trial", "calibration"):
        mode_groups = copy.deepcopy(groups)
        mode_labels = dict(labels)
        mode_endpoints = dict(endpoint_labels)
        if mode == "calibration":
            by_name = {j.get("name"): j for j in mode_groups}
            by_name["POLICY-HARNESS"]["members"].remove("h:host:26")
            by_name["PROBE"]["members"].append("h:host:26")
            for prefix in ("h", "b", "e"):
                mode_labels[f"{prefix}:host:26"] = "clock_probe"
            mode_endpoints["e:host:26"] = "clock_probe"
        for values in itertools.product((False, True), repeat=4):
            connected = dict(zip(sorted(SIZES), values))
            graph = {}
            for group in mode_groups:
                for member in group["members"][1:]:
                    edge(graph, group["members"][0], member)
            for role, node, _ in contacts:
                # Two FPGA pull-downs stay with the physical input, behind its removable plug.
                if node not in ("fpga:21", "fpga:26"):
                    edge(graph, f"e:{node}", f"b:{node}")
                if connected[role]:
                    edge(graph, f"b:{node}", f"h:{node}")
            for role, node, _ in contacts:
                start = f"e:{node}"
                seen = component(graph, start)
                reached_endpoints = seen & set(mode_endpoints)
                expected_reached = {start}
                if connected[role]:
                    expected_reached = {other for other, net in mode_endpoints.items()
                                        if connected[other.split(":")[1]] and
                                        net == mode_endpoints[start]}
                require(reached_endpoints == expected_reached,
                        f"{mode} {connected}: signal connectivity for {start}")
                require(all(mode_labels[n] == mode_endpoints[start] for n in seen),
                        f"{mode} {connected}: unrelated nets bridged at {start}")
            require(ground_nodes <= component(graph, "g:host"), "fixed grounds remain connected")
            for res, fpga_pin in (("R_RESET", 21), ("R_POLICY", 26)):
                require(f"r:{res}:a" in component(graph, f"e:fpga:{fpga_pin}") and
                        ground_nodes <= component(graph, f"r:{res}:b"),
                        f"{mode} {connected}: {res} physically remains at FPGA input/ground")
            # Supply reaches each pull-up only through HOST's removable contact.
            for res in ("R_SDA", "R_SCL", "R_IRQ"):
                require(("e:host:27" in component(graph, f"r:{res}:a")) == connected["host"],
                        f"{mode} {connected}: {res} removable source feed")
            if mode == "calibration":
                require("e:fpga:26" not in component(graph, "e:host:26"),
                        "calibration GP28 never joins policy")
            state_checks.append({"mode": mode, "connected": connected, "signal_paths_match": not errors})
    return {"passed": not errors, "errors": errors, "disconnect_states": state_checks,
            "contacts": {c["role"]: len(c["contacts"]) for c in connectors},
            "fixed_ground_endpoints": len(ground_endpoints), "resistor_placements": 5,
            "junction_blocks": 13, "direct_wires": 20}


def negative_controls(plan, wiring):
    controls = []
    names = ["omit_host_pullup", "move_reset_resistor", "move_policy_resistor", "wrong_irq_resistor",
             "omit_ground", "duplicate_pin", "old_recorder_request", "swap_recorder_channels",
             "use_vga", "retain_fpga25", "duplicate_host37_shell", "drop_fpga_irq", "wrong_policy_gpio",
             "bridge_probe_policy", "cross_sda_scl_junction", "omit_irq_controller_wire",
             "move_reset_lead_to_harness", "junction_over_capacity", "stale_wiring_hash",
             "calibration_keep_policy", "calibration_live_move", "shell_as_ground",
             "policy_junction_wrong_side", "move_policy_lead_to_harness"]
    for name in names:
        changed = copy.deepcopy(plan)
        roles = {c["role"]: c for c in changed["connectors"]}
        junctions = {j["name"]: j for j in changed["junctions"]}
        if name == "omit_host_pullup": roles["host"]["contacts"].pop()
        elif name == "move_reset_resistor": changed["resistors"][2]["side"] = "harness"
        elif name == "move_policy_resistor": changed["resistors"][4]["side"] = "harness"
        elif name == "wrong_irq_resistor": changed["resistors"][3]["ohms"] = 4700
        elif name == "omit_ground": changed["grounds"].pop()
        elif name == "duplicate_pin": roles["host"]["contacts"][1]["pin"] = 1
        elif name == "old_recorder_request": roles["recorder"]["contacts"][5]["net"] = "loader_request"
        elif name == "swap_recorder_channels":
            roles["recorder"]["contacts"][5]["net"] = "policy"
            roles["recorder"]["contacts"][6]["net"] = "irq_n"
        elif name == "use_vga": roles["recorder"]["rows"] = 3
        elif name == "retain_fpga25": roles["fpga"]["positions"] = 25
        elif name == "duplicate_host37_shell":
            roles["fpga"].update(positions=37, rows=2, shell_family="DC",
                                 board_half="BRKEAD37F-R", harness_half="BRKEAD37M-T")
        elif name == "drop_fpga_irq": roles["fpga"]["contacts"].pop(24)
        elif name == "wrong_policy_gpio": roles["host"]["contacts"][25]["board_endpoint"]["gpio"] = 27
        elif name == "bridge_probe_policy":
            changed["direct_wires"].append({"net": "policy", "members": ["h:host:26", "h:fpga:22"]})
        elif name == "cross_sda_scl_junction": junctions["SDA"]["members"][0] = "h:host:25"
        elif name == "omit_irq_controller_wire": junctions["IRQ"]["members"].remove("h:controller:5")
        elif name == "move_reset_lead_to_harness":
            junctions["RESET-FPGA"]["members"].remove("r:R_RESET:a")
            junctions["RESET-HARNESS"]["members"].append("r:R_RESET:a")
        elif name == "junction_over_capacity": junctions["SDA"]["members"].append("h:host:24")
        elif name == "stale_wiring_hash": changed["based_on"]["sha256"] = "0" * 64
        elif name == "calibration_keep_policy": changed["calibration"]["remove_before_add"] = False
        elif name == "calibration_live_move": changed["calibration"]["no_live_switching"] = False
        elif name == "shell_as_ground": roles["host"]["shell"] = "ground"
        elif name == "policy_junction_wrong_side": junctions["POLICY-FPGA"]["side"] = "harness"
        elif name == "move_policy_lead_to_harness":
            junctions["POLICY-FPGA"]["members"].remove("r:R_POLICY:a")
            junctions["POLICY-HARNESS"]["members"].append("r:R_POLICY:a")
        outcome = check(changed, wiring)
        controls.append({"mutation": name, "rejected": not outcome["passed"], "reasons": outcome["errors"]})
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output exists; preserve previous evidence and choose a fresh path")
    plan, wiring = json.loads(PLAN.read_text()), json.loads(WIRING.read_text())
    report = check(plan, wiring)
    controls = negative_controls(plan, wiring)
    report.update({"schema": "mcp23017-fixture-connectors-check-v1", "negative_controls": controls,
        "inputs_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in (PLAN, WIRING, Path(__file__))}, "physical_measurement": False,
        "limits": ["Logical topology and component placement only; no geometry, copper, analogue or physical validation.",
                   "Sixteen disconnection combinations per mode are checks, not permission to operate powered subsets.",
                   "Resistor leads are traced but resistance is not simulated; this is not a leakage/current model.",
                   "GP28 calibration rewiring is a documented manual operation; no physical interlock is claimed."]})
    report["passed"] = report["passed"] and all(c["rejected"] for c in controls)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"passed": report["passed"], "disconnect_states": len(report.get("disconnect_states", [])),
                      "negative_controls_rejected": sum(c["rejected"] for c in controls),
                      "errors": report["errors"]}))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
