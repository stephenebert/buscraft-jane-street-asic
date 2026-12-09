#!/usr/bin/env python3
"""Challenge the saved-view reviewer without invoking STA or modifying inputs."""
import copy
import tempfile
import unittest
from pathlib import Path

import run


class ReviewChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        std = run.PDK / "libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
        cls.directions = run.library_directions(std.read_text())
        cls.text = (run.FLOW / "final/nl" / (run.TOP + ".nl.v")).read_text()
        cls.cells, cls.sinks, cls.drivers = run.parse_netlist(cls.text, cls.directions)
        cls.sdc = (run.FLOW / "final/sdc" / (run.TOP + ".sdc")).read_text()

    def chain(self, sinks=None):
        return run.trace_chain("request_meta", "request_sync", self.cells,
                               self.sinks if sinks is None else sinks, self.drivers, self.directions)

    def test_five_real_chains(self):
        for _, first, second in run.PAIRS:
            record = run.trace_chain(first, second, self.cells, self.sinks, self.drivers, self.directions)
            self.assertEqual(record["first_stage_sink_count"], 1)

    def test_extra_first_stage_fanout(self):
        sinks = copy.deepcopy(self.sinks)
        sinks["request_meta"].append(("other_consumer", "D"))
        with self.assertRaisesRegex(ValueError, "fanout is not one"):
            self.chain(sinks)

    def test_output_alias_is_counted(self):
        text = self.text.replace("assign uio_oe[0] = net;", "assign uio_oe[0] = request_meta;")
        _, sinks, _ = run.parse_netlist(text, self.directions)
        self.assertIn(("@output:uio_oe[0]", "alias"), sinks["request_meta"])
        with self.assertRaisesRegex(ValueError, "fanout is not one"):
            self.chain(sinks)

    def test_general_alias_refused(self):
        with self.assertRaisesRegex(ValueError, "Unsupported net assignment"):
            run.parse_netlist(self.text + "\nassign hidden = request_meta;\n", self.directions)

    def test_wrong_gating_root(self):
        cells = copy.deepcopy(self.cells)
        cells["input1"]["pins"]["A"] = "uio_in[1]"
        with self.assertRaisesRegex(ValueError, "unexpected asynchronous/state input"):
            run.check_control_cone("net374", "enabled_qualified_reset", cells, self.drivers, self.directions)

    def test_wrong_gating_polarity(self):
        with self.assertRaisesRegex(ValueError, "gating function differs"):
            run.check_control_cone("net382", "enabled_qualified_reset", self.cells, self.drivers, self.directions)

    def test_timing_exception_refused(self):
        run.validate_sdc(self.sdc)
        with self.assertRaisesRegex(ValueError, "Unexpected timing exception"):
            run.validate_sdc(self.sdc + "\nset_false_path -from [get_ports rst_n]\n")

    def test_changed_delay_load_and_derate(self):
        for old, new in (("set_input_delay 10.0000", "set_input_delay 0.0000"),
                         ("set_load -pin_load 0.0060", "set_load -pin_load 0.0000"),
                         ("set_timing_derate -early 0.9500", "set_timing_derate -early 1.0000")):
            with self.assertRaises(ValueError):
                run.validate_sdc(self.sdc.replace(old, new, 1))

    def test_changed_artifact_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "artifact"
            path.write_bytes(b"original")
            digest = run.sha(path)
            run.bound(path, digest)
            path.write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                run.bound(path, digest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
