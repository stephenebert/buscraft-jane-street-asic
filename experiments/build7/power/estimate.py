# SPDX-License-Identifier: Apache-2.0
"""Run local OpenSTA on matched activity and two deliberately uninformative controls."""

import argparse
from pathlib import Path
import subprocess

from .activity import CASES, TOP
from .accounting import IMAGE, INSTANCES


CORNERS = ['typ_1p20V_25C', 'fast_1p32V_m40C', 'slow_1p08V_125C']


def tcl(name, corner):
    memory = corner.replace('m40C', 'm55C')
    scope = (
        'wrong/hierarchy'
        if name == 'wrong-scope'
        else ('can_tb/dut' if name == 'can-race' else 'pins_tb/dut')
    )
    activity = 'uart-base' if name == 'wrong-scope' else name
    command = (
        '' if name == 'no-vcd' else f'read_vcd -scope {scope} /work/{activity}/activity.vcd'
    )
    return f"""define_corners nom_{corner}
read_liberty -corner nom_{corner} /work/sg13cmos5l_stdcell_{corner}.lib
read_liberty -corner nom_{corner} /work/RM_IHPSG13_1P_512x16_c2_bm_bist_{memory}.lib
read_verilog /work/{TOP}.nl.v
link_design {TOP}
read_spef -corner nom_{corner} /work/{TOP}.nom.spef
read_sdc /work/{TOP}.sdc
report_units
{command}
puts "ANNOTATIONS"
report_activity_annotation -report_unannotated
puts "CLOCK"
puts [get_property [get_pins clkbuf_0_clk/A] activity]
puts "POWER"
report_power -corner nom_{corner} -format json -digits 12
puts "END_POWER"
puts "INSTANCES"
report_power -corner nom_{corner} -highest_power_instances {INSTANCES} -format json -digits 12
puts "END_INSTANCES"
"""


def run(folder, name, corner):
    path = folder / name / corner
    path.mkdir(exist_ok=True, parents=True)
    cmd = path / 'report.tcl'
    cmd.write_text(tcl(name, corner))
    print(name, corner, flush=True)
    with (path / 'report.log').open('w') as log:
        subprocess.run(
            [
                'docker',
                'run',
                '--rm',
                '--network',
                'none',
                '--platform',
                'linux/arm64',
                '-v',
                f'{folder}:/work:ro',
                '--entrypoint',
                'sta',
                IMAGE,
                '-no_splash',
                '-exit',
                '/work/' + str(cmd.relative_to(folder)),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    root = parser.parse_args().folder.resolve()
    for corner in CORNERS:
        for case in CASES:
            run(root, case, corner)
    for case in ('wrong-scope', 'no-vcd'):
        run(root, case, CORNERS[0])
