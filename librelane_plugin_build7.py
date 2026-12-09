# SPDX-License-Identifier: Apache-2.0
"""Apply the registered post-global-routing Build 7 repair before detailed routing."""
import hashlib
import json
from pathlib import Path
import subprocess

from librelane.common import Path as View
from librelane.state import DesignFormat as DF
from librelane.steps import Step

HERE = Path(__file__).resolve().parent / "experiments/build7/physical"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@Step.factory.register()
class BufferRepair(Step):
    id = "Project.BufferRepair"
    name = "Reproduce the post-routing timing Build 7 repair"
    inputs = [DF.ODB, DF.DEF, DF.NETLIST]
    outputs = [DF.ODB, DF.DEF, DF.NETLIST, DF.POWERED_NETLIST]
    config_vars = []

    def run(self, state_in, **kwargs):
        target = Path(self.step_dir).resolve()
        receipt = json.loads((HERE / "repair.json").read_text())
        for name in ("eco.tcl", "stock.sdc"):
            if digest(HERE / name) != receipt[name]:
                raise ValueError(f"Unexpected repair input {name}")
        db = Path(state_in[DF.ODB])
        inputs = {fmt.id: digest(state_in[fmt]) for fmt in self.inputs}
        if inputs != receipt["input_views"]:
            raise ValueError(f"Unexpected global routing checkpoint {inputs}")
        libs = Path(self.config["PDK_ROOT"]) / self.config["PDK"] / "libs.ref"
        script = (HERE / "eco.tcl").read_text()
        script = script.replace("/libs/", f"{libs}/").replace("read_db $base.odb", f"read_db {{{db}}}")
        script = script.replace("read_sdc /work/stock.sdc", f"read_sdc {{{HERE / 'stock.sdc'}}}")
        # A hosted workspace itself contains /work/. Touch only the literal
        # output operands of the three write commands, never an injected path.
        for verb, ext in (("db", "odb"), ("verilog", "v"), ("def", "def")):
            source = f"write_{verb} /work/improved.{ext}"
            if script.count(source) != 1:
                raise ValueError(f"Missing output command {source}")
            script = script.replace(source, f"write_{verb} {{{target / ('improved.' + ext)}}}")
        script = script.replace("set base /input/45-openroad-resizertimingpostgrt/$core", "")
        (target / "apply.tcl").write_text(script)
        cmd = ["openroad", "-exit", "-threads", "4", "-no_splash", str(target / "apply.tcl")]
        with (target / "repair.log").open("w") as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
        outputs = {name: digest(target / name) for name in receipt["outputs"]}
        if outputs != receipt["outputs"]:
            raise ValueError(f"Unexpected repair output {outputs}")
        (target / "verified.json").write_text(json.dumps({"input_views": inputs, "outputs": outputs}, indent=2) + "\n")
        # Drop the stale supply-annotated view. Detailed routing rewrites it.
        return {DF.ODB: View(str(target / "improved.odb")), DF.DEF: View(str(target / "improved.def")),
                DF.NETLIST: View(str(target / "improved.v")), DF.POWERED_NETLIST: None}, {}
