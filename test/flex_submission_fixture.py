# SPDX-License-Identifier: Apache-2.0
"""Reconstruct qualified flex-v2 submission inputs in an isolated test root."""
import json
from pathlib import Path
import shutil
from tools import check_flex_submission as binding

ROOT=Path(__file__).resolve().parents[1]


def populate(root, source=ROOT):
    root,source=Path(root),Path(source)
    manifest=json.loads((source/'results/flexibility_evidence/manifest.json').read_text())
    paths={item['copy'] for item in manifest['files']}
    paths|={'results/flexibility_evidence/manifest.json','.github/workflows/gds.yaml'}
    paths|={'experiments/flexibility/rtl/'+name for name in binding.RTL}
    for name in paths:
        destination=root/name;destination.parent.mkdir(parents=True,exist_ok=True)
        origin = source/'hardware/build3'/name if name == '.github/workflows/gds.yaml' else source/name
        shutil.copyfile(origin, destination)
    # Production src/info selects flex-v3. Historical checker fixtures must
    # instead reproduce the exact preserved fixed-bank qualification.
    (root/'src').mkdir(exist_ok=True)
    for name in binding.RTL:
        shutil.copyfile(source/'experiments/flexibility/rtl'/name,root/'src'/name)
    shutil.copyfile(source/'results/flexibility_evidence/flexibility-precheck-04/input/info.yaml',root/'info.yaml')
    qualified=json.loads((source/binding.QUALIFIED/'input/config.json').read_text())
    generated={'DESIGN_NAME','VERILOG_FILES','DIE_AREA','FP_DEF_TEMPLATE','VDD_PIN','GND_PIN','RT_MAX_LAYER'}
    (root/'src/config.json').write_text(json.dumps({k:v for k,v in qualified.items() if k not in generated}))
    return root
