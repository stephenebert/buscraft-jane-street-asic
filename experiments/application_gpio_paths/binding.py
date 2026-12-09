# SPDX-License-Identifier: Apache-2.0
"""Recompute patched/guest sources, closing preparation-to-execution binding."""
from pathlib import Path
import re
from experiments.both_edge_repair.patches import patch,prior_capture_fix
from experiments.application_gpio_paths.guest_sources import guest,physical_outputs

ROOT=Path(__file__).resolve().parents[2]


def same(actual,expected,message):
    if actual!=expected:raise ValueError(message)


def verify_derivations(output,plan):
    output=Path(output);original=output/'original-sources'
    for name in ('driver_irq.c','cdev_event_level.c','patches.py','prepare.py','prepare.sh'):
        same((output/'build-tool-source'/name).read_bytes(),(ROOT/'experiments/both_edge_repair'/name).read_bytes(),'preparation tool differs from frozen execution source: '+name)
    for name in ('drivers/gpio/gpiolib-cdev.c','include/linux/gpio/driver.h'):
        same((output/'patched-kernel-sources'/name).read_bytes(),patch(name,(original/name).read_bytes()),'core derivation differs: '+name)
    for variant in ('capture_fix','edge_snapshot'):
        for name in ('pinctrl-mcp23s08.c','pinctrl-mcp23s08.h','pinctrl-mcp23s08_i2c.c'):
            raw=(original/'driver'/name).read_bytes()
            expected=prior_capture_fix(raw) if variant=='capture_fix' and name=='pinctrl-mcp23s08.c' else patch(name,raw) if variant=='edge_snapshot' and name!='pinctrl-mcp23s08_i2c.c' else raw
            actual=(output/'driver-source'/variant/name).read_bytes()
            same(actual,expected,'driver derivation differs: '+variant+'/'+name)
            if name=='pinctrl-mcp23s08.c':
                pattern=rb'^static int mcp23s08_get\(.*?^\}\n'
                same(re.findall(pattern,actual,re.M|re.S),re.findall(pattern,raw,re.M|re.S),'ordinary GPIO get changed')
    same((output/'guests/outputs.c').read_text(),physical_outputs(),'physical wrapper derivation differs')
    for spec in plan['cases']:
        key=f"{spec['abi']}-{spec['edge_request']}-low{int(spec['active_low'])}"
        same((output/'guests'/(key+'.c')).read_text(),guest(spec),'guest derivation differs: '+key)
    return dict(status='passed',core_sources=2,driver_variants=2,ordinary_gpio_get_unchanged=True,
        baseline_callback='absent; zero-initialized gpio_chip optional field',candidate_callback='scoped immutable raw event metadata')
