# SPDX-License-Identifier: Apache-2.0
"""Check a saved private Build 6 evidence directory with only Python."""
import csv
import hashlib
import json
from pathlib import Path
import sys

from examples.build6.decode import check_all, require
from examples.build6.advanced.decode import check as check_buses
from examples.build6.advanced.controls import controls
from experiments.build6.bench.decode import check as check_peers


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def samples(file, result, negative=False):
    require(sha(file) == result["sha256"], "timing trace identity")
    with file.open() as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 625, "timing trace length")
    misses = 0
    for n, row in enumerate(rows):
        f, b = divmod(n, 25)
        require((int(row["frame"]), int(row["pulse"]), int(row["phase_ns"])) ==
                (f, b+1, (b+7*f)%25), "phase grid")
        expected = str(1-b%2)
        require(row["late_low"] == row["expected"] == expected, "late read")
        require(row["at_100ns"] in ("0", "1"), "unknown level")
        misses += row["at_100ns"] != expected
    require(misses == result["misses"] and bool(misses) == negative, "unexpected deadline outcome")
    require(max(float(r["transition_delay_ns"]) for r in rows) == result["max_ns"], "peak delay")
    return misses


def verify(base):
    inventory = read(base/"manifest.json")
    for name, expected in inventory.items():
        require(sha(base/name) == expected, f"file identity changed: {name}")
    physical = read(base/"physical-review.json")
    proof = read(base/"equivalence.json")
    net = physical["input_hashes"]["netlist"]
    require(all(physical["passed"].values()), "unmet physical check")
    require(proof["status"] == "passed" and proof["netlist_sha256"] == net, "proof identity")
    require(len(proof["negative_control"]["eqy_failed_partitions"]) == 2, "address mutation")
    require(not any(read(base/"electrical.json").values()), "unresolved electrical rule")
    info = read(base/"inputs.json")
    require(info["layout"] == physical["input_hashes"], "layout identity")
    require(info["rtl_sha256"] == proof["exact_rtl_sources_sha256"], "RTL identities")
    require(all(n == 0 for n in physical["electrical"].values()), "electrical counts")
    audit = base/"audit"
    precheck = read(audit/"precheck.json")
    require(precheck["status"] == "passed" and precheck["counts"] ==
            {"passed":10, "failures":0, "errors":0, "skipped":0}, "precheck counts")
    require(all(precheck[k+"_sha256"] == v for k, v in physical["input_hashes"].items()),
            "prechecked artifacts")
    masks = read(audit/"macro-gds-comparison.json")
    require(masks["candidate"] == info["layout"]["gds"] and masks["tested_polygon_layers"] == 27
            and all(v["xor_empty"] for v in masks["layers"].values()), "memory mask geometry")
    contacts = read(audit/"rail-contacts.json")
    require(len(contacts["matching_stripes_per_pin"]) == 5 and contacts["opposing_supply_overlaps"] == 0,
            "power contacts")
    require(read(audit/"obstruction-audit.json")["metal_present_in_full_box"] == 0, "overlap")
    bounds = read(audit/"bounds.json")
    require(bounds["netlist_sha256"] == net and bounds["all_closed_and_under_100ns"], "static timing")
    for values in bounds["corners"].values():
        require(min(values["setup_slack_ns"], values["hold_slack_ns"]) >= 0
                and values["response_bound_ns"] <= 100, "timing margin")
    if info["candidate"] == "route03":
        eco = read(base/"eco.json")
        binding = read(audit/"eco-binding.json")
        require(binding["original"] == eco and binding["inserted_buffer_count"] == 23
                and sha(base/"eco.tcl") == eco["script"], "repair identity")
        require(read(audit/"repair.json")["route_netlist"] == net, "repair netlist")
        require(all(v["original"] == v["rerun"] for v in read(audit/"repair-repeated.json").values()),
                "repair replay")
    print("Layout and proof receipts agree on", net)
    for name in ("serial", "buses"):
        folder = base/name
        gate = read(folder/"summary.json")
        rtl = read(folder/"rtl.json")
        require(gate["sources_sha256"]["tt_um_stephen_ebert_flex6.nl.v"] == net, name+" netlist")
        require(gate["reference_summary_sha256"] == sha(folder/"rtl.json"), name+" reference")
        if name == "serial":
            require(gate["captured_sha256"] == rtl["captured_sha256"], "RTL and gate serial traces")
            for path, checksum in gate["captured_sha256"].items():
                require(sha(folder/path) == checksum, path)
            decoded = check_all(folder)
        else:
            require(sha(folder/"pins.csv") == gate["pins_sha256"] == rtl["pins_sha256"], "bus traces")
            require(sha(folder/"stimulus.txt") == gate["stimulus_sha256"] == rtl["stimulus_sha256"], "host edges")
            for path, image in gate["images"].items():
                require(sha(folder/path) == image["sha256"] == rtl["images"][path]["sha256"], path)
            decoded = check_buses(folder/"pins.csv")
            require(len(controls(folder/"pins.csv")) == 7, "mutation count")
        require(json.loads(json.dumps(decoded)) == gate["decoded"] == rtl["decoded"], name+" decode")
        print("PASS", name, "functional pin replay and RTL comparison")
    timing = base/"timing"
    measured = read(timing/"verified.json")
    inputs = read(timing/"inputs.json")
    require(sha(timing/"inputs.json") == measured["inputs"], "timing metadata")
    require(inputs["sources"]["tt_um_stephen_ebert_flex6.nl.v"] == net, "timing netlist")
    require(set(measured["corners"]) == set(inputs["corners"]) and len(inputs["corners"]) == 3, "corners")
    probes = read(timing/"macro/results.json")
    require(len(probes) == 15 and measured["macro_probes"] == 480, "macro coverage")
    for rows in probes.values():
        require(len(rows) == 32 and len({(b,e) for b,e,_,_ in rows}) == 32 and
                all(abs(a-b) <= 0.00501 for _,_,a,b in rows), "SRAM delay")
    for corner, result in measured["corners"].items():
        view = timing/corner
        for name, hashes in result["sha256"].items():
            for filename, expected in hashes.items():
                require(sha(view/name/filename) == expected, "peer inputs and outputs")
        require(json.loads(json.dumps(check_peers(view))) == result["decoded"], "timed peer replay")
        samples(view/"alternating/samples.csv", result["alternating"])
        print("PASS", corner, "625 deadline checks and all three concurrent peer cases")
        if "_slow_" in corner:
            count = samples(view/"added-delay/samples.csv", result["extra_10ns_return"], True)
            print("PASS added-delay control detected", count, "late transitions with correct late samples")
    print("PASS offline replay. This checks recordings and receipts. It does not rerun the physical tools.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
