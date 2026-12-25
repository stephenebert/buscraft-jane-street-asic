# SPDX-License-Identifier: Apache-2.0
"""Recheck the routed supplies with a temporary SRAM abstract for PSM only."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

from librelane.common import Path as View
from librelane.state import DesignFormat as DF, State
from librelane.steps import Step
from librelane.steps.openroad import IRDropReport
from tools.sram_ir_view import SRAM, digest, make_view, require

# Instance and four Metal4 coordinates in nm for each marker in run 51668998658.
# Also reproduced on the archived Build 7 DEF with OpenROAD v26.4.post5.
MARKERS = "77bfd265b8a00331d7a62e73e93d44bd094db2d06e692a44fb6c2639b6268cb8"


def check_markers(report):
    text = report.read_text().replace("\\", "")
    # OpenROAD lists the two sources in either order. Keep the net name,
    # instance, marker type, layer and all four coordinates mandatory.
    text = re.sub(r"(?m)^(\s*srcs: )inst:(\S+) net:VPWR$", r"\1net:VPWR inst:\2", text)
    pattern = (r"violation type: Shorts\s+srcs: net:VPWR inst:(\S+)\s+"
               r"bbox = \(([\d.]+), ([\d.]+)\) - \(([\d.]+), ([\d.]+)\) on Layer Metal4\s*")
    hits = re.findall(pattern, text)
    require(len(hits) == 40 and not re.sub(pattern, "", text), "Unexpected power-grid report")
    boxes = sorted((inst, *(round(float(x)*1000) for x in xy)) for inst, *xy in hits)
    require(hashlib.sha256(json.dumps(boxes).encode()).hexdigest() == MARKERS,
            "Stock grid markers differ from the 40 verified SRAM gaps")


def openroad(folder, script, commands):
    tcl = folder / (script + ".tcl")
    tcl.write_text(commands)
    with (folder / (script + ".log")).open("w") as log:
        subprocess.run(["openroad", "-exit", "-threads", "4", "-no_splash", str(tcl)],
                       cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True)


@Step.factory.register()
class SramIRDrop(IRDropReport):
    id = "Project.SramIRDrop"
    name = "Check original supply grid and calculate IR drop with verified SRAM gaps"

    def run(self, state_in, **kwargs):
        out = Path(self.step_dir).resolve()
        db = Path(state_in[DF.ODB]).resolve()
        original = digest(db)
        # Test the real routed database first. Any new marker stops the run.
        openroad(out, "stock", "read_db {" + str(db) + "}\n" + """
write_def routed.def
if {![catch {check_power_grid -net VPWR -error_file stock-VPWR.rpt} msg] || $msg ne "PSM-0069"} {
    error "Unexpected stock VPWR result $msg"
}
check_power_grid -net VGND -error_file stock-VGND.rpt
""")
        check_markers(out / "stock-VPWR.rpt")
        stock = (out / "stock.log").read_text()
        require(stock.count("PSM-0043") == 40 and stock.count("[ERROR") == 1,
                "Unexpected stock power-grid diagnostics")
        root = Path(self.config["PDK_ROOT"]) / self.config["PDK"] / "libs.ref"
        make_view(root / "sg13cmos5l_sram", out)
        tech, = self.toolbox.filter_views(self.config, self.config["TECH_LEFS"])
        cells = self.config["CELL_LEFS"]
        require(list(self.config["MACROS"]) == [SRAM], "Unexpected macro set")
        # Private readback. No database or DEF is returned to the flow.
        openroad(out, "readback", "read_lef -tech {" + str(tech) + "}\n" +
                 "".join("read_lef {" + str(lef) + "}\n" for lef in cells) +
                 "read_lef analysis.lef\nread_def routed.def\nset cell " + SRAM + """
set n 0
foreach inst [[ord::get_db_block] getInsts] {
    if {[[$inst getMaster] getName] ne $cell} continue
    incr n
    foreach {pin net} {VDD! VPWR VDDARRAY! VPWR VSS! VGND} {
        set actual [[[$inst findITerm $pin] getNet] getName]
        puts "SUPPLY [$inst getName]/$pin = $actual"
        if {$actual ne $net} {error "Incorrect supply"}
    }
}
if {$n != 5} {error "Expected five SRAMs"}
write_def readback.def
write_db readback.odb
foreach net {VPWR VGND} {check_power_grid -net $net -error_file $net-grid.rpt}
""")
        a, b = [(out / name).read_bytes() for name in ("routed.def", "readback.def")]
        for section in (b"PINS", b"SPECIALNETS"):
            def payload(data):
                return data.split(b"\n" + section + b" ", 1)[1].split(b"\nEND " + section, 1)[0]
            require(payload(a) == payload(b), "Changed " + section.decode())
        private = State(state_in, overrides={DF.ODB: View(str(out / "readback.odb"))},
                        metrics=state_in.metrics)
        views, metrics = super().run(private, **kwargs)
        require(not views and original == digest(db), "IR analysis changed a design view")
        report = (out / "irdrop.rpt").read_text()
        require(sorted(re.findall(r"^Net\s*:\s*(\S+)", report, re.M)) == ["VGND", "VPWR"]
                and report.count("Percentage drop") == 2, "Missing IR results")
        for rail in ("VPWR", "VGND"):
            require((out / ("net-" + rail + ".csv")).stat().st_size > 100, "Missing voltages")
        proof = dict(routed_odb=original, routed_def=digest(out / "routed.def"),
                     readback_def=digest(out / "readback.def"), stock_markers=MARKERS,
                     supplies=["VPWR", "VGND"], sram_connections=15)
        (out / "ir-check.json").write_text(json.dumps(proof, indent=2) + "\n")
        print("Both rails passed connectivity and IR analysis. Routed views unchanged.", flush=True)
        return views, metrics
