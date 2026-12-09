# SPDX-License-Identifier: Apache-2.0
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from experiments.hx711_linux.audit import audit


CAPTURE = Path(__file__).resolve().parents[1] / "experiments/hx711_linux/routed-recordings.zip"


class HX711TransportAudit(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        with ZipFile(CAPTURE) as archive:
            for name in ("run.json", "gpio.csv", "pins.csv", "console.log"):
                (self.folder / name).write_bytes(archive.read("primary/nominal/" + name))

    def change_event(self, original_request, **updates):
        path = self.folder / "gpio.csv"
        with path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        next(row for row in rows if row["request"] == original_request).update(updates)
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def assert_rejected(self, check):
        verdict = audit(self.folder)
        self.assertFalse(verdict["checks"][check])
        self.assertFalse(verdict["execution_pass"])

    def test_retained_capture(self):
        self.assertTrue(audit(self.folder)["execution_pass"])

    def test_write_requires_acknowledgement(self):
        self.change_event("L", reply="?")
        self.assert_rejected("transport")

    def test_unknown_request_with_valid_acknowledgement(self):
        self.change_event("L", request="?")
        self.assert_rejected("transport")

    def test_write_must_match_clock_level(self):
        self.change_event("L", request="H")
        self.assert_rejected("every_gpio_operation_matches_public_pins")

    def test_conflicting_guest_error_counts(self):
        path = self.folder / "console.log"
        console = path.read_text()
        path.write_text(console.replace("TRANSPORT_ERRORS=0", "TRANSPORT_ERRORS=0\nTRANSPORT_ERRORS=1"))
        self.assert_rejected("transport")
