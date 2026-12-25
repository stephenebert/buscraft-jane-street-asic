# SPDX-License-Identifier: Apache-2.0
"""Isolate the 19 nets identified by the 3.1.0 trials' extracted timing reports."""
import json
from pathlib import Path
import subprocess

from librelane.common import Path as View
from librelane.state import DesignFormat as DF
from librelane.steps import Step
from tools.sram_ir_view import digest, require

ROOT = Path(__file__).resolve().parent
# The same GRT checkpoint appeared in runs 51666099094, 51668998658 and 51690273422.
INPUTS = {
    "def": "4a0854340ea863e619b7627a3d7b9bc8cc456dd79ff44ffe557f6cbdbb40f565",
    "nl": "bfcbbf692a36df531f8446a53035c6e17b6dc1f565becca3e98c389e127ceb30",
    "odb": "b7349ad9ae2dbf1587af03c5e616c59039dec8b99838e3d875d3db4213d25436",
}
OUTPUTS = {
    "trial.def": "7d16bb8f095993501780d4ec15c7256dde190aeb9a106d2c6f249f95563c972c",
    "trial.nl.v": "ef20e406c67374482059b30bbb85fc032170936fffbea51d31e74c81edcfcb68",
    "trial.pnl.v": "92ac7b159010cb56b5a81e86e97750d1cf21d6a8e37fe87e071b32d581651f5f",
}


@Step.factory.register()
class TrialBuffers(Step):
    id = "Project.TrialBuffers"
    name = "Isolate 19 long connections on the LibreLane 3.1.0 checkpoint"
    inputs = [DF.ODB, DF.DEF, DF.NETLIST]
    outputs = [*inputs, DF.POWERED_NETLIST]
    config_vars = []

    def run(self, state_in, **kwargs):
        out = Path(self.step_dir).resolve()
        inputs = {fmt.id: digest(Path(state_in[fmt])) for fmt in self.inputs}
        require(inputs == INPUTS, f"Unexpected 3.1.0 checkpoint {inputs}")
        libs = Path(self.config["PDK_ROOT"]) / self.config["PDK"] / "libs.ref"
        sdc = ROOT / "experiments/build7/physical/stock.sdc"
        script = ROOT / "tools/compat_buffer.tcl"
        db = Path(state_in[DF.ODB]).resolve()
        (out / "apply.tcl").write_text(
            f"set argv [list {{{libs}}} {{{db}}} {{{sdc}}}]\nsource {{{script}}}\n")
        with (out / "buffers.log").open("w") as log:
            subprocess.run(["openroad", "-no_splash", "-exit", "-threads", "4", "apply.tcl"],
                           cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
        outputs = {name: digest(out / name) for name in OUTPUTS}
        require(outputs == OUTPUTS, f"Unexpected buffer result {outputs}")
        outputs["trial.odb"] = digest(out / "trial.odb")
        (out / "verified.json").write_text(json.dumps(dict(inputs=inputs, outputs=outputs), indent=2)+"\n")
        return {DF.ODB: View(str(out / "trial.odb")), DF.DEF: View(str(out / "trial.def")),
                DF.NETLIST: View(str(out / "trial.nl.v")),
                DF.POWERED_NETLIST: View(str(out / "trial.pnl.v"))}, {}
