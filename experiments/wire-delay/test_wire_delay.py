# SPDX-License-Identifier: Apache-2.0
"""Fast tests with two buffers. The chip probe is a separate opt-in run."""

import json
from functools import partial
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import guarded
import wire_delay as wire


def read_probe():
    return (wire.HERE / "probe.sdf").read_bytes()


class Files(unittest.TestCase):
    def test_only_wires(self):
        raw = read_probe()
        converted = wire._wire_numbers(raw)
        before = raw.splitlines()
        after = converted.splitlines()
        self.assertEqual(len(before), len(after))
        for a, b in zip(before, after):
            self.assertEqual(a != b, b"INTERCONNECT" in a)
        self.assertIn(b"(1:200:223)", converted)
        with self.assertRaises(ValueError):
            wire._wire_numbers(converted)
        with self.assertRaises(ValueError):
            wire._wire_numbers(raw.replace(b"1ns", b"1ps"))

    def test_refuse_unknown_or_preconverted_files(self):
        with self.assertRaises(ValueError):
            wire._registered_view(wire._wire_numbers(read_probe()))
        with self.assertRaises(ValueError):
            wire._registered_view(read_probe())

    def test_calls(self):
        source = (wire.HERE / "probe.sv").read_text()
        added = wire.instrument(source, macro="TIMED")
        self.assertIn("bc_wire_proof", added)
        self.assertIn("dut.clkbuf_regs_0_clk.A", added)
        nested = source.replace(", dut);", ", sub.dut);")
        self.assertIn("sub.dut.clkbuf_regs_0_clk.A", wire.instrument(nested, "sub.dut"))
        for text in [source + source, added, source.replace("1ps/1ps", "1ns/1ps"), nested]:
            with self.assertRaises(ValueError):
                wire.instrument(text)

    def test_cli_from_another_directory(self):
        with TemporaryDirectory() as folder:
            source = (wire.HERE / "probe.sv").read_text().replace(", dut);", ", bench.dut);")
            fixture = Path(folder) / "before.sv"
            fixture.write_text(source)
            cmd = [
                sys.executable,
                "-B",
                wire.HERE / "guarded.py",
                "instrument",
                "before.sv",
                "after.sv",
                "--dut",
                "bench.dut",
                "--macro",
                "TIMED",
            ]
            subprocess.run(cmd, cwd=folder, check=True)
            result = (Path(folder) / "after.sv").read_text()
            self.assertEqual(result, wire.instrument(source, "bench.dut", "TIMED"))
            self.assertEqual(fixture.read_text(), source)
            # Reject accidental overwrite and an unguarded simulation.
            for args in (cmd, cmd[:3] + ["run", "vvp", "chip.vvp"]):
                fail = subprocess.run(args, cwd=folder, capture_output=True, text=True)
                self.assertNotEqual(fail.returncode, 0)
            self.assertEqual((Path(folder) / "after.sv").read_text(), result)

    def test_wrong_behavior(self):
        for outputs in [
            [(1, 2, 3, 4, 5)],
            [wire.CELL_ONLY, wire.CELL_ONLY],
            [wire.GOOD, wire.CELL_ONLY, wire.GOOD],
        ]:
            with patch.object(wire, "_probe_trace", side_effect=outputs), patch.object(
                subprocess, "run"
            ), self.assertRaises(ValueError):
                wire._calibrate("mock-compiler", "mock-runtime")

    def test_native_uses_original(self):
        with patch.object(wire, "_probe_trace", return_value=wire.GOOD), patch.object(
            subprocess, "run"
        ), patch.object(wire, "_wire_numbers") as converter:
            self.assertEqual(wire._calibrate("native-compiler", "native-runtime"), "native")
            converter.assert_not_called()

    def test_no_duplicate_or_missing_sdf(self):
        with self.assertRaises(ValueError):
            wire.run_verified(["vvp", "+SDF=a.sdf", "+SDF=b.sdf"])
        with self.assertRaises(ValueError):
            wire.run_verified(["vvp", "+SDF=a.sdf", "+WIRE_RISE_PS=0"])


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "needs Icarus")
class Simulation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        raw = read_probe().replace(b"buf1", b"clkbuf_regs_0_clk")
        raw = raw.replace(b"(0.001:0.200:0.223))", b"(0.001:0.190:0.194))")
        self.assertEqual(wire._clock_wire(raw), (223, 194))
        (self.work / "probe.sdf").write_bytes(raw)

        # Replace the inventory only in the test process. The runtime path,
        # parser, guarded invocation and proof checks run unmodified.
        table = self.work / "test-inputs.json"
        table.write_text(json.dumps({"views": {"test": {"adapted": wire.sha256(raw).hexdigest()}}}))
        converted = wire._wire_numbers(raw)
        overrides = patch.multiple(
            wire,
            MANIFEST=table,
            MANIFEST_SHA=wire.sha256(table.read_bytes()).hexdigest(),
            WIRE_PS_SHA={"test": wire.sha256(converted).hexdigest()},
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        self.cmd = [Path(shutil.which("vvp")), Path("test.vvp"), "+SDF=probe.sdf"]
        self.options = dict(cwd=self.work, capture_output=True, text=True)

    def compile(self, guarded=True):
        source = (wire.HERE / "probe.sv").read_text().replace("buf1", "clkbuf_regs_0_clk")
        source = source.replace(
            '    initial begin\n        $sdf_annotate("probe.sdf", dut);',
            "    string sdf;\n    initial begin\n"
            '        if (!$value$plusargs("SDF=%s", sdf)) $fatal(1, "no SDF");\n'
            "        $sdf_annotate(sdf, dut);",
        )
        if guarded:
            source = wire.instrument(source)
        (self.work / "test.sv").write_text(source)
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-gspecify",
                "-ginterconnect",
                "-DNAMED_FORK",
                "-Tmax",
                "-s",
                "tb",
                "-o",
                "test.vvp",
                "test.sv",
            ],
            cwd=self.work,
            check=True,
        )

    def test_end_to_end(self):
        self.compile()
        raw = (self.work / "probe.sdf").read_bytes()
        result = wire.run_verified(self.cmd, **self.options)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((self.work / "probe.sdf").read_bytes(), raw)
        files = [
            Path(v.split("=", 1)[1])
            for v in result.args
            if str(v).startswith(("+SDF=", "+WIRE_PROOF="))
        ]
        self.assertEqual(len(files), 2)
        self.assertTrue(all(not f.exists() for f in files))
        self.assertIn("e 10760 1", result.stdout)
        self.assertIn("e 20731 0", result.stdout)

    def test_cli_execution(self):
        self.compile()
        cmd = [
            "run",
            shutil.which("vvp"),
            str(self.work / "test.vvp"),
            "+SDF=" + str(self.work / "probe.sdf"),
        ]
        with patch.object(
            guarded, "run_verified", wraps=partial(wire.run_verified, capture_output=True)
        ) as call:
            guarded.main(cmd)
        call.assert_called_once_with(cmd[1:], iverilog="iverilog", check=True)

    def test_wrong_rise_and_fall_rejected(self):
        self.compile()
        for rise, fall in [(220, 194), (223, 191)]:
            with self.assertRaises(subprocess.CalledProcessError):
                with wire.verified_sdf(self.work / "probe.sdf") as view:
                    subprocess.run(
                        [
                            *self.cmd[:2],
                            "+SDF=" + str(view.path),
                            view.guard_args[0],
                            f"+WIRE_RISE_PS={rise}",
                            f"+WIRE_FALL_PS={fall}",
                        ],
                        check=True,
                        **self.options,
                    )

    def test_missing_guard_rejected_even_on_zero_exit(self):
        self.compile(guarded=False)
        with self.assertRaisesRegex(RuntimeError, "clock-wire"):
            wire.run_verified(self.cmd, **self.options)


if __name__ == "__main__":
    unittest.main()
