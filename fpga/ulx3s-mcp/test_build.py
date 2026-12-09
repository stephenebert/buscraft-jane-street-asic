#!/usr/bin/env python3
"""Test report acceptance using copies of an actual routed MCP23017 ULX3S build.

Run: python3 fpga/ulx3s-mcp/test_build.py --build-dir build/<completed-build> -v
No synthesis, routing, programming or networking occurs. Each negative case
changes one fact in a fresh copy; a specific ValueError must reject that fact.
These tests assess the report checker, not physical board operation.
"""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPORT_FILES = ("synth.json", "routed.json", "timing.json", "routed.config", "nextpnr.log")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BuildReportTests(unittest.TestCase):
    build_dir = None
    suite_dir = ROOT / "build/tools/oss-cad-suite"

    @classmethod
    def setUpClass(cls):
        if cls.build_dir is None:
            raise unittest.SkipTest("Use the CLI with --build-dir pointing to real routed artifacts")
        spec = importlib.util.spec_from_file_location("ulx3s_build_under_test", HERE / "build.py")
        cls.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.builder)
        cls.pin_map = json.loads((HERE / "pin-map.json").read_text())
        database = cls.suite_dir / "share/trellis/database/ECP5/LFE5U-85F/iodb.json"
        cls.package_map = json.loads(database.read_text())["packages"]["CABGA381"]
        cls.original_hashes = {name: sha(cls.build_dir / name) for name in REPORT_FILES}

    @classmethod
    def tearDownClass(cls):
        if cls.original_hashes != {name: sha(cls.build_dir / name) for name in REPORT_FILES}:
            raise AssertionError("Original routed build artifacts changed during acceptance tests")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ulx3s-report-control-")
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        for name in REPORT_FILES:
            shutil.copyfile(self.build_dir / name, self.output / name)

    def check(self):
        return self.builder.check_reports(self.output, self.pin_map, self.package_map)

    def edit_json(self, name, edit):
        path = self.output / name
        data = json.loads(path.read_text())
        edit(data)
        path.write_text(json.dumps(data) + "\n")

    def edit_routed(self, edit):
        self.edit_json("routed.json", lambda data: edit(data["modules"]["top"]["cells"]))

    @staticmethod
    def bus_cell(cells, name="sda"):
        return next(cell for key, cell in cells.items()
                    if cell["type"] == "TRELLIS_IO" and key.removesuffix("$tr_io") == name)

    def test_genuine_routed_reports_pass(self):
        result = self.check()
        self.assertEqual(set(result["pins"]), {pin["signal"] for pin in self.pin_map["signals"]})
        self.assertGreaterEqual(result["fmax_mhz"]["achieved"], 20)

    def test_achieved_frequency_below_twenty_is_rejected(self):
        def edit(data):
            self.assertEqual(len(data["fmax"]), 1)
            next(iter(data["fmax"].values()))["achieved"] = 19.999
        self.edit_json("timing.json", edit)
        with self.assertRaisesRegex(ValueError, "Internal 20 MHz timing not met"):
            self.check()

    def test_missing_timed_clock_is_rejected(self):
        self.edit_json("timing.json", lambda data: data["fmax"].clear())
        with self.assertRaisesRegex(ValueError, "Unexpected/missing timed clock"):
            self.check()

    def test_relaxed_clock_constraint_is_rejected(self):
        def edit(data):
            frequency = next(iter(data["fmax"].values()))
            frequency["constraint"] -= 1
        self.edit_json("timing.json", edit)
        with self.assertRaisesRegex(ValueError, "Internal 20 MHz timing not met"):
            self.check()

    def test_wrong_package_location_is_rejected(self):
        def edit(cells):
            cell = self.bus_cell(cells)
            cell["attributes"]["LOC"] = next(pin["ball"] for pin in self.pin_map["signals"]
                                              if pin["ball"] != cell["attributes"]["LOC"])
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Wrong package pin or voltage type: sda"):
            self.check()

    def test_wrong_physical_bel_with_correct_location_is_rejected(self):
        def edit(cells):
            cell = self.bus_cell(cells)
            cell["attributes"]["NEXTPNR_BEL"] = self.bus_cell(cells, "scl")["attributes"]["NEXTPNR_BEL"]
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Routed BEL disagrees with package database: sda"):
            self.check()

    def test_bus_data_driven_high_is_rejected(self):
        def edit(cells):
            self.bus_cell(cells)["connections"]["I"] = cells["$PACKER_VCC"]["connections"]["F"][:]
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Bus pad must have constant-low data"):
            self.check()

    def test_missing_async_path_group_is_rejected(self):
        def edit(data):
            paths = data["critical_paths"]
            omitted = [(path["from"], path["to"]) for path in paths
                       if path["from"] == "<async>" and path["to"] == "<async>"]
            self.assertTrue(omitted, "The genuine report must contain the group before mutation")
            data["critical_paths"] = [path for path in paths
                                      if (path["from"], path["to"]) not in omitted]
        self.edit_json("timing.json", edit)
        with self.assertRaisesRegex(ValueError, "Timing report omitted expected asynchronous paths"):
            self.check()

    def test_wrong_pll_divider_is_rejected(self):
        def edit(cells):
            pll = next(cell for cell in cells.values() if cell["type"] == "EHXPLLL")
            bits = pll["parameters"]["CLKI_DIV"]
            pll["parameters"]["CLKI_DIV"] = format(int(bits, 2) + 1, "0" + str(len(bits)) + "b")
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Wrong PLL CLKI_DIV"):
            self.check()

    def test_missing_physical_io_cell_is_rejected(self):
        def edit(cells):
            key = next(key for key, cell in cells.items()
                       if cell["type"] == "TRELLIS_IO" and key.removesuffix("$tr_io") == "sda")
            del cells[key]
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Routed IO inventory mismatch"):
            self.check()


    def test_irq_cannot_be_tied_to_constant(self):
        def edit(cells):
            self.bus_cell(cells, "irq_n")["connections"]["I"] = cells["$PACKER_GND"]["connections"]["F"][:]
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "IRQ must expose"):
            self.check()

    def test_policy_must_remain_input_only(self):
        def edit(cells):
            self.bus_cell(cells, "policy")["parameters"]["DIR"] = "BIDIR"
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Wrong IO direction: policy"):
            self.check()

    def test_policy_requires_default_pulldown(self):
        def edit(cells):
            self.bus_cell(cells, "policy")["attributes"]["PULLMODE"] = "UP"
        self.edit_routed(edit)
        with self.assertRaisesRegex(ValueError, "Unexpected pull: policy"):
            self.check()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=BuildReportTests.suite_dir)
    args, unittest_args = parser.parse_known_args()
    BuildReportTests.build_dir = args.build_dir.resolve()
    BuildReportTests.suite_dir = args.suite.resolve()
    unittest.main(argv=[sys.argv[0]] + unittest_args)


if __name__ == "__main__":
    main()
