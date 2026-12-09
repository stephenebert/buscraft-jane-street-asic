#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline harness audit, including deliberately unsafe mutation controls.

Validates the wiring plan, not a physical assembly or firmware execution.
Run from any directory; --output optionally writes a fresh JSON report.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
WIRING = Path(__file__).with_name("wiring.json")
FPGA_MAP = ROOT / "fpga/ulx3s-mcp/pin-map.json"
FPGA_REV = "cc1817d28f9d111e109465ecef8577c49e9a100f"
PICO_REV = "34dfb87309abda0c73e8cbc454f999fd8eaca73f"
PICO_SVG_SHA = "46975d5ffc71c6737225ad6f3b675e3653fb49e21c4d5eaad24c2d5c8b8c7adc"

# Independently transcribed from the official Pico diagram referenced in wiring.json.
# These are physical header numbers, not RP2040 package pads or GPIO numbers.
PICO_PINS = {
    0: 1, 1: 2, 2: 4, 3: 5, 4: 6, 5: 7, 6: 9, 7: 10,
    8: 11, 9: 12, 10: 14, 11: 15, 12: 16, 13: 17, 14: 19,
    15: 20, 16: 21, 17: 22, 18: 24, 19: 25, 20: 26, 21: 27,
    22: 29, 26: 31, 27: 32, 28: 34,
}
GROUND_PINS = [3, 8, 13, 18, 23, 28, 33, 38]
HOST_SIGNALS = {
    **{f"loader_data[{i}]": i for i in range(8)},
    "loader_request": 8, "loader_command[0]": 9, "loader_command[1]": 10,
    "loader_acknowledge": 11, **{f"status[{i}]": 12 + i for i in range(8)},
    "reset_n": 20, "trigger": 21, "done": 22,
    "sda": 26, "scl": 27, "policy": 28,
}
CONTROLLER_SIGNALS = {"trigger": 2, "done": 3, "sda": 4, "scl": 5, "irq_n": 6}
RECORDER_SIGNALS = {
    "sda": 0, "scl": 1, "trigger": 2, "clock_probe": 3,
    "done": 4, "irq_n": 5, "policy": 6, "reset_n": 7,
}
FPGA_FIELDS = (
    "board_net", "ball", "header", "schematic_female_angled_pin",
    "male_vertical_pin", "bank",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_pico_mode(device, signal, gpio):
    if device == "host":
        return "push_pull_output" if gpio <= 10 or gpio in (20, 21, 28) else "input"
    if device == "controller":
        if signal in ("sda", "scl"):
            return "open_drain"
        return "push_pull_output" if signal == "done" else "input"
    return "input"


def validate(wiring):
    """Raise ValueError on a missing, contradictory or unsafe planned connection."""
    require(wiring["schema_version"] == 1, "unsupported schema")
    require(wiring["physically_verified"] is False, "physical verification unsupported")
    hardware = wiring["hardware"]
    require(hardware["fpga"] == {
        "board": "ULX3S", "revision": "v3.1.7", "part": "LFE5U-85F-6BG381C",
        "source_revision": FPGA_REV,
    }, "unsupported FPGA board profile")
    for device in ("host", "controller", "recorder"):
        require(hardware[device]["board"] == "Raspberry Pi Pico H" and
                hardware[device]["mcu"] == "RP2040" and
                hardware[device]["wireless"] is False, "unsupported Pico board")
    provenance = wiring["provenance"]
    for key, relative in (("fpga_map", "fpga/ulx3s-mcp/pin-map.json"),
                          ("fpga_sources", "fpga/ulx3s-mcp/board-sources.json")):
        require(provenance[key]["path"] == relative, "provenance path changed")
        require(provenance[key]["sha256"] == sha256(ROOT / relative),
                "pinned FPGA source hash changed")
    require(provenance["fpga_sources"]["source_revision"] == FPGA_REV,
            "source revision changed")
    pico_source = provenance["pico_pinout"]
    require(pico_source["source_revision"] == PICO_REV and
            pico_source["sha256"] == PICO_SVG_SHA and
            pico_source["url"] ==
            f"https://raw.githubusercontent.com/raspberrypi/documentation/{PICO_REV}/"
            "documentation/asciidoc/microcontrollers/pico-series/images/pico-pinout.svg",
            "Pico source identity changed")
    # No network: this checks recorded provenance. The initial diagram inspection
    # is human/model review, not a new download or schematic derivation per run.
    pinout = wiring["pico_physical_pins"]
    require(pinout["gpio"] == {str(k): v for k, v in PICO_PINS.items()},
            "Pico physical pin table mismatch")
    require(pinout["ground"] == GROUND_PINS and pinout["3V3_OUT"] == 36 and
            pinout["not_connected_power_control"] == [30, 35, 37, 39, 40],
            "Pico power/control pin table mismatch")
    require(wiring["connector_conventions"]["actual_mating_view_verified"] is False,
            "actual connector orientation is not yet verified")
    board_map = json.loads(FPGA_MAP.read_text())
    require(board_map["revision"] == FPGA_REV, "wrong FPGA map revision")
    external = {r["signal"]: r for r in board_map["signals"] if "header" in r}
    require(len(external) == 26, "expected exactly 26 FPGA external signals")
    require(set(external) == (set(HOST_SIGNALS) - {"trigger", "done"}) | {"irq_n", "clock_probe"},
            "FPGA signal set changed")

    nets = wiring["nets"]
    names = [n["name"] for n in nets]
    require(len(names) == len(set(names)), "duplicate net name")
    require(set(names) == set(HOST_SIGNALS) | {"ground", "pullup_3v3", "irq_n", "clock_probe"},
            "missing or unexpected net")
    observed = {d: {} for d in ("host", "controller", "recorder")}
    seen_fpga = set()
    seen_contacts = set()
    ground_devices = []
    power_sources = []
    for net in nets:
        name = net["name"]
        expected_kind = ("ground" if name == "ground" else
                         "power" if name == "pullup_3v3" else
                         "open_drain" if name in ("sda", "scl") else "logic")
        require(net["kind"] == expected_kind, "wrong net kind")
        require(net["nominal_voltage"] == (0 if name == "ground" else 3.3),
                "only 3.3 V signals and ground are allowed")
        modes = []
        for ep in net["endpoints"]:
            device, mode = ep["device"], ep["mode"]
            require(device in hardware, "unexpected board")
            modes.append(mode)
            if device == "fpga":
                # Track BOTH numbering conventions; neither may reuse a contact.
                for convention in ("schematic_female_angled_pin", "male_vertical_pin"):
                    contact = (device, convention, ep["header"], ep[convention])
                    require(contact not in seen_contacts, "duplicate FPGA contact")
                    seen_contacts.add(contact)
                female, male = ep["schematic_female_angled_pin"], ep["male_vertical_pin"]
                require(1 <= female <= 40 and male == ((female - 1) ^ 1) + 1,
                        "ULX3S connector convention mismatch")
                require(ep["header"] in ("J1", "J2"), "unknown FPGA header")
                if name == "ground":
                    require(set(ep) == {"device", "header", "schematic_female_angled_pin",
                            "male_vertical_pin", "board_net", "mode"}, "extra ground fields")
                    require(female == 3 and ep["board_net"] == "GND" and mode == "ground",
                            "wrong FPGA ground connection")
                    ground_devices.append(device + ":" + ep["header"])
                else:
                    require(name in external, "FPGA power/reserved pin in harness")
                    row = external[name]
                    require(set(ep) == {"device", "fpga_signal", "mode", *FPGA_FIELDS},
                            "unexpected FPGA endpoint fields")
                    require(ep["fpga_signal"] == name and
                            all(ep[key] == row[key] for key in FPGA_FIELDS),
                            "FPGA endpoint disagrees with pinned map")
                    require(mode == ("push_pull_output" if name == "irq_n" else {"input": "input", "output": "push_pull_output",
                                     "inout": "open_drain"}[row["direction"]]),
                            "wrong FPGA drive direction")
                    require(name not in seen_fpga, "duplicate FPGA endpoint")
                    seen_fpga.add(name)
            else:
                physical = ep["physical_pin"]
                contact = (device, physical)
                require(contact not in seen_contacts, "duplicate Pico physical contact")
                seen_contacts.add(contact)
                if name in ("ground", "pullup_3v3"):
                    require(set(ep) == {"device", "physical_pin", "pin_name", "mode"},
                            "unexpected Pico power endpoint fields")
                    if name == "ground":
                        require(physical == 3 and ep["pin_name"] == "GND" and mode == "ground",
                                "wrong Pico ground connection")
                        ground_devices.append(device)
                    else:
                        require(device == "host" and physical == 36 and
                                ep["pin_name"] == "3V3_OUT" and mode == "power_source",
                                "regulator outputs must not be joined")
                        power_sources.append((device, physical))
                else:
                    require(set(ep) == {"device", "gpio", "physical_pin", "mode"},
                            "unexpected Pico GPIO fields")
                    gpio = ep["gpio"]
                    require(type(gpio) is int and gpio in PICO_PINS,
                            "reserved/unexposed GPIO in harness")
                    require(physical == PICO_PINS[gpio], "GPIO physical pin mismatch")
                    require(name not in observed[device], "duplicate Pico logical endpoint")
                    observed[device][name] = gpio
                    require(mode == expected_pico_mode(device, name, gpio),
                            "wrong Pico drive direction")
        if expected_kind == "logic":
            require(modes.count("push_pull_output") == 1 and
                    all(m in ("input", "push_pull_output") for m in modes),
                    "logic net needs exactly one output and input-only taps")
        elif expected_kind == "open_drain":
            require(modes.count("open_drain") == 2 and modes.count("input") == 2,
                    "bus needs two open-drain devices and two input-only taps")
    require(seen_fpga == set(external), "missing FPGA signal")
    require(observed == {"host": HOST_SIGNALS, "controller": CONTROLLER_SIGNALS,
                         "recorder": RECORDER_SIGNALS}, "missing or misrouted Pico endpoint")
    require(sorted(ground_devices) == ["controller", "fpga:J1", "fpga:J2", "host", "recorder"],
            "each board/header needs its declared ground")
    require(power_sources == [("host", 36)], "exactly one designated pull-up supply required")
    require(wiring["recorder_channel_order"] == list(RECORDER_SIGNALS),
            "recorder channel order changed")
    require(wiring["resistors"] == [
        {"id": "R_SDA", "ohms": 4700, "net_a": "pullup_3v3", "net_b": "sda"},
        {"id": "R_SCL", "ohms": 4700, "net_a": "pullup_3v3", "net_b": "scl"},
        {"id": "R_RESET", "ohms": 10000, "net_a": "reset_n", "net_b": "ground"},
        {"id": "R_IRQ", "ohms": 10000, "net_a": "pullup_3v3", "net_b": "irq_n"},
        {"id": "R_POLICY", "ohms": 10000, "net_a": "policy", "net_b": "ground"},
    ], "pull-up/reset resistor network mismatch")
    require(wiring["rules"]["gpio_voltage"] == 3.3 and
            wiring["rules"]["pico_internal_bus_pulls"] == "disabled",
            "voltage or bus pull rule mismatch")
    require(wiring["calibration"] == {
        "firmware": "mcp_host_probe", "host_gpio": 28, "trial_net": "policy",
        "calibration_net": "clock_probe", "change_only_while_powered_off_and_signal_harness_isolated": True,
        "never_join_clock_probe_and_policy": True, "return_to_trial_wiring_before_host_trial_firmware": True,
    }, "calibration isolation rule changed")
    return {"fpga_signal_count": len(seen_fpga), "net_count": len(nets),
            "pico_gpio_count": {d: len(m) for d, m in observed.items()},
            "physical_validation": False}


class WiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good = json.loads(WIRING.read_text())

    def test_reference_harness(self):
        self.assertEqual(validate(self.good)["fpga_signal_count"], 26)

    def reject(self, change):
        bad = copy.deepcopy(self.good)
        change(bad)
        with self.assertRaises(ValueError):
            validate(bad)

    @staticmethod
    def ep(wiring, net, device):
        return next(e for n in wiring["nets"] if n["name"] == net
                    for e in n["endpoints"] if e["device"] == device)

    def test_connector_number_swap_rejected(self):
        self.reject(lambda w: self.ep(w, "sda", "fpga").update(male_vertical_pin=14))

    def test_gpio_number_confused_with_physical_pin_rejected(self):
        self.reject(lambda w: self.ep(w, "policy", "host").update(physical_pin=28))

    def test_conflicting_recorder_output_rejected(self):
        self.reject(lambda w: self.ep(w, "irq_n", "recorder").update(mode="push_pull_output"))

    def test_push_pull_i2c_rejected(self):
        self.reject(lambda w: self.ep(w, "sda", "controller").update(mode="push_pull_output"))

    def test_reserved_gpio_rejected(self):
        self.reject(lambda w: self.ep(w, "policy", "host").update(gpio=29))

    def test_vbus_endpoint_rejected(self):
        self.reject(lambda w: self.ep(w, "scl", "controller").update(physical_pin=40))

    def test_fpga_5v_endpoint_rejected(self):
        self.reject(lambda w: self.ep(w, "sda", "fpga").update(
            schematic_female_angled_pin=39, male_vertical_pin=40))

    def test_joined_regulators_rejected(self):
        def change(w):
            next(n for n in w["nets"] if n["name"] == "pullup_3v3")["endpoints"].append(
                {"device": "controller", "physical_pin": 36,
                 "pin_name": "3V3_OUT", "mode": "power_source"})
        self.reject(change)

    def test_duplicate_contact_rejected(self):
        self.reject(lambda w: self.ep(w, "policy", "host").update(gpio=27, physical_pin=32))

    def test_missing_policy_output_rejected(self):
        def change(w):
            n = next(n for n in w["nets"] if n["name"] == "policy")
            n["endpoints"] = [e for e in n["endpoints"] if e["device"] != "host"]
        self.reject(change)

    def test_missing_pullup_rejected(self):
        self.reject(lambda w: w["resistors"].pop(0))

    def test_revision_substitution_rejected(self):
        self.reject(lambda w: w["hardware"]["fpga"].update(revision="v3.1.8"))

    def test_wrong_pinout_source_rejected(self):
        self.reject(lambda w: w["provenance"]["pico_pinout"].update(sha256="0" * 64))


    def test_clock_probe_joined_to_policy_rejected(self):
        def change(w):
            n = next(n for n in w["nets"] if n["name"] == "clock_probe")
            n["endpoints"].append({"device":"host","gpio":28,"physical_pin":34,"mode":"input"})
        self.reject(change)

    def test_calibration_live_rewire_rejected(self):
        self.reject(lambda w:w["calibration"].update(change_only_while_powered_off_and_signal_harness_isolated=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="optional fresh JSON report path")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("refusing to overwrite report")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(WiringTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    report = {
        "schema_version": 1, "passed": result.wasSuccessful(),
        "scope": "Offline source-derived wiring plan and unsafe mutation checks only",
        "tests_run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
        "source_sha256": {str(p.relative_to(ROOT)): sha256(p)
                          for p in (WIRING, Path(__file__).resolve(), FPGA_MAP)},
    }
    if result.wasSuccessful():
        report["validated"] = validate(json.loads(WIRING.read_text()))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as out:
            json.dump(report, out, indent=2)
            out.write("\n")
    print(json.dumps(report, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
