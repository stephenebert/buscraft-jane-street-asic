# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the historical build-input fixture without changing evidence."""
import json
from pathlib import Path
import shutil

from tools import check_routing_evidence as evidence

ROOT = Path(__file__).resolve().parents[1]
GENERATED = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE',
             'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}


def copy_frozen_routing(root):
    root = Path(root)
    manifest = json.loads((ROOT / evidence.BASE / 'manifest.json').read_text())
    paths = {row['copy'] for row in manifest['files']}
    paths |= {evidence.BASE + '/manifest.json', evidence.QUALIFICATION, '.github/workflows/gds.yaml'}
    paths |= {'experiments/pin_routing/rtl/' + name for name in ('flex_top.v', 'flex_loader.v')}
    for name in paths:
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        origin = ROOT / 'hardware/build3' / name if name == '.github/workflows/gds.yaml' else ROOT / name
        shutil.copyfile(origin, destination)
    (root / 'src').mkdir(exist_ok=True)
    shutil.copyfile(ROOT / 'experiments/flexibility/rtl/flex_core.v', root / 'src/flex_core.v')
    for name in ('flex_top.v', 'flex_loader.v'):
        shutil.copyfile(ROOT / 'experiments/pin_routing/rtl' / name, root / 'src' / name)
    shutil.copyfile(ROOT / evidence.BASE / 'official/input/info.yaml', root / 'info.yaml')
    config = json.loads((ROOT / evidence.BASE / 'physical/input/config.json').read_text())
    (root / 'src/config.json').write_text(json.dumps({k: v for k, v in config.items() if k not in GENERATED}))
    return root
