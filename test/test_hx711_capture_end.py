# SPDX-License-Identifier: Apache-2.0
"""A quiet HX711 alarm is meaningful only if the capture covered all seven frames."""
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from experiments.hx711_monitor.check_linux import check_pair, rows
from tools.check_buscraft_build import verify


EXPERIMENTS = Path(__file__).resolve().parents[1] / "experiments"


class HX711CaptureEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = verify()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.captures = Path(temp.name) / "linux"
        with ZipFile(EXPERIMENTS / "hx711_monitor/recordings.zip") as archive:
            for name in archive.namelist():
                if name.startswith("linux/"):
                    archive.extract(name, temp.name)
        self.on = self.captures / "nominal-on"
        self.reference = ZipFile(EXPERIMENTS / "hx711_linux/routed-recordings.zip")
        self.addCleanup(self.reference.close)

    def verify_nominal(self):
        return check_pair(self.captures, "nominal", self.reference, self.build)

    def write_alarm(self, case, records):
        with (case / "alarm.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=("time_ps", "alarm", "oe", "pins", "event"))
            writer.writeheader()
            writer.writerows(records)

    def mark_complete(self):
        for case in (self.captures / "nominal-off", self.on):
            samples = [dict(row, event="sample") for row in rows(case, "alarm.csv")]
            end_time = rows(case, "gpio.csv")[-1]["time_ps"]
            self.write_alarm(case, [*samples, dict(samples[-1], time_ps=end_time, event="end")])

    def test_complete_quiet_capture(self):
        self.mark_complete()
        verdict = self.verify_nominal()
        self.assertEqual(verdict["runs"]["on"]["alarmed_wire_frames"], [])
        self.assertEqual(verdict["identical_gpio_exchanges"], 568)

    def test_quiet_capture_truncated_to_first_sample(self):
        self.mark_complete()
        self.write_alarm(self.on, rows(self.on, "alarm.csv")[:1])
        with self.assertRaisesRegex(ValueError, "missing final alarm capture end marker"):
            self.verify_nominal()

    def test_complete_samples_without_end(self):
        self.mark_complete()
        self.write_alarm(self.on, rows(self.on, "alarm.csv")[:-1])
        with self.assertRaisesRegex(ValueError, "missing final alarm capture end marker"):
            self.verify_nominal()

    def test_duplicate_end(self):
        self.mark_complete()
        alarm = rows(self.on, "alarm.csv")
        self.write_alarm(self.on, [*alarm, alarm[-1]])
        with self.assertRaisesRegex(ValueError, "unexpected event"):
            self.verify_nominal()

    def test_end_must_follow_last_falling_edge(self):
        self.mark_complete()
        alarm = rows(self.on, "alarm.csv")
        final_fall = rows(self.on, "pins.csv")[-1]
        self.assertEqual(final_fall["sck"], "0")
        for delta in (-1, 0):
            with self.subTest(delta=delta):
                alarm[-1]["time_ps"] = str(int(final_fall["time_ps"]) + delta)
                self.write_alarm(self.on, alarm)
                with self.assertRaisesRegex(ValueError, "final frame"):
                    self.verify_nominal()

    def test_end_must_match_last_gpio_exchange(self):
        self.mark_complete()
        alarm = rows(self.on, "alarm.csv")
        alarm[-1]["time_ps"] = str(int(alarm[-1]["time_ps"]) - 1)
        self.write_alarm(self.on, alarm)
        with self.assertRaisesRegex(ValueError, "final GPIO timestamp"):
            self.verify_nominal()

    def test_end_without_intermediate_sensor_transitions(self):
        self.mark_complete()
        alarm = rows(self.on, "alarm.csv")
        self.write_alarm(self.on, [alarm[0], alarm[-1]])
        with self.assertRaisesRegex(ValueError, "DOUT changes"):
            self.verify_nominal()

    def test_unmarked_archive_is_not_a_new_capture(self):
        with self.assertRaisesRegex(ValueError, "missing final alarm capture end marker"):
            self.verify_nominal()

    def test_archived_command_accepts_only_the_original_recordings(self):
        command = [sys.executable, str(EXPERIMENTS / "hx711_monitor/check_linux.py"),
                   str(self.captures), "--archived"]
        original = subprocess.run(command, capture_output=True, text=True, check=True)
        verdict = json.loads(original.stdout)
        self.assertEqual(verdict["stale"]["runs"]["on"]["alarmed_application_reads"], [3, 4])
        alarm = self.on / "alarm.csv"
        alarm.write_bytes(b"".join(alarm.read_bytes().splitlines(keepends=True)[:2]))
        truncated = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(truncated.returncode, 0)
        self.assertIn("file differs from the frozen recording: linux/nominal-on/alarm.csv", truncated.stderr)


if __name__ == "__main__":
    unittest.main()
