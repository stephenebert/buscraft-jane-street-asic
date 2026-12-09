# SPDX-License-Identifier: Apache-2.0
"""Use the frozen public loader and compare complete pin histories on two models."""

import os
from pathlib import Path
import subprocess

from ..blind import run as base
from tools import protocol_program as isa
from tools.hardware_profile import WIDE


def validate(words):
    return isa.validate_words(words, WIDE, instruction_set=isa.WORD_INSTRUCTION_SET)


def image(words):
    return "".join(f"{word:04x}\n" for word in validate(words))


class Bench:
    """Compile once per batch. Each invocation starts a separate simulator process."""

    def __init__(self, folder, gates=True, archive=None):
        base.require(__debug__, "verification needs assertions")
        self.root = Path(folder).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        base.check_inputs()
        archive = Path(archive or os.environ["B7_PHYSICAL"])
        base.require(
            base.digest(archive.read_bytes()) == base.FREEZE["physical_zip"], "physical kit"
        )
        self.models = ["rtl", "gates"] if gates else ["rtl"]
        self.binaries = {}
        for model in self.models:
            folder = self.root / model
            folder.mkdir(exist_ok=True)
            base.extract_models(archive, folder, model == "gates")
            sources = [folder / f for f in base.RAM]
            sources += (
                [folder / f for f in (*base.CELLS, base.NET)]
                if model == "gates"
                else [base.ROOT / "src" / f for f in base.RTL]
            )
            binary = folder / "trial.vvp"
            subprocess.run(
                [
                    "iverilog",
                    "-g2012",
                    "-DFUNCTIONAL",
                    "-s",
                    "pins_tb",
                    "-I",
                    base.LOADER.parent,
                    "-I",
                    base.ROOT / "src",
                    "-o",
                    binary,
                    *sources,
                    base.HERE / "pins_tb.sv",
                ],
                check=True,
                cwd=folder,
            )
            self.binaries[model] = binary

    def run(self, words, events, output, model):
        image_text = image(words)
        stimulus = base.stimulus_text(events)
        output = Path(output)
        output.mkdir(parents=True, exist_ok=False)
        (output / "image.hex").write_text(image_text)
        (output / "host.txt").write_text(stimulus)
        with (output / "simulation.log").open("w") as log:
            r = subprocess.run(
                ["vvp", self.binaries[model], f"+SIZE={len(words)}"],
                cwd=output,
                timeout=2400,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        report = (output / "simulation.log").read_text()
        base.require(
            r.returncode == 0 and f"verified_words={len(words)} arms=1 engine=0" in report,
            f"{model} failed: {report[-480:]}",
        )
        path = output / "pins.csv"
        rows = base.capture(path, events)
        base.require(
            all(len(r) == 5 and all(0 <= n <= 255 for n in r[1:]) for r in rows), "pin width"
        )
        return rows

    def compare(self, words, events, output):
        results = {}
        for model in self.models:
            results[model] = self.run(words, events, Path(output) / model, model)
        if "gates" in results:
            base.require(results["rtl"] == results["gates"], "captured pin mismatch")
        return results["rtl"]
