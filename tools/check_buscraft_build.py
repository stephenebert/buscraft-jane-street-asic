#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Identify the selected submission and verify its registered source inputs."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_flex_submission import require, sha

EVIDENCE = 'experiments/prepared_bit/build4-output-repair-evidence.zip'
EVIDENCE_SHA = 'f189a666b6df5688f2af1636b7719ec376cb5334260fd13df59e5511359f2aa7'
HOOK = 'experiments/qualification_8x4/sensor_output_eco.tcl'
STOCK_RECEIPT = 'experiments/qualification_8x4/stock-sensor-layout.json'
STOCK_RECEIPT_SHA = 'aeb62d4304433d27ce26034fbfcedd02bc1688a0b94b98094e0eb27e97ab4f86'
TIMING_FILES = ('src/sensor_route.sdc', 'src/signoff.sdc')
PROJECT_FILES = ('info.yaml', 'src/config.json', 'src/flex_core.v', 'src/flex_loader.v',
                 'src/flex_top.v', 'docs/info.md', *TIMING_FILES)


def verify(root=ROOT):
    root = Path(root).resolve()
    require(sha(root / EVIDENCE) == EVIDENCE_SHA, 'Qualified 8x4 evidence archive changed')
    with ZipFile(root / EVIDENCE) as archive:
        inputs = json.loads(archive.read('checks/same-inputs.json'))
        result = json.loads(archive.read('verified.json'))
    require(sha(root / STOCK_RECEIPT) == STOCK_RECEIPT_SHA, 'Stock layout receipt changed')
    stock = json.loads((root / STOCK_RECEIPT).read_text())
    files = {name: sha(root / name) for name in PROJECT_FILES}
    require(files == stock['source_sha256'], 'Qualified stock layout inputs changed')
    historical = {name: inputs['rtl_and_configuration'][name] for name in PROJECT_FILES if name not in TIMING_FILES}
    for name in historical.keys() - {'src/config.json'}:
        require(files[name] == historical[name], 'Earlier qualified source changed: ' + name)
    require(sha(root / HOOK) == inputs['extra_layout_inputs']['sensor_output_eco.tcl'],
            'Qualified 8x4 layout hook changed')
    return dict(schema='buscraft-build4-binding-v2', status='passed', hardware_profile='edge-shift-v1',
                clock_hz=40_000_000, tiles='8x4', hardware_identity=result['gate_identity'],
                source_sha256=files, local_stock_exports_sha256=stock['exports_sha256'],
                stock_receipt_sha256=STOCK_RECEIPT_SHA,
                archived_hook_build=dict(source_sha256=historical, hook_sha256=sha(root / HOOK),
                                         evidence_sha256=EVIDENCE_SHA, exports_sha256=result['exports_sha256']),
                physical_flow_rerun=False)


def verify_current(root=ROOT):
    """Use the input identity for the top selected by Tiny Tapeout."""
    root = Path(root).resolve()
    project = json.loads((root / "info.yaml").read_text())["project"]
    if project["top_module"] != "tt_um_stephen_ebert_flex512":
        return verify(root)
    manifest = root / "experiments/sram512/qualification-inputs.sha256"
    require(sha(manifest) == "813f708c3fb9ad349f6898bb29e227fb57f76f9ec6735d5c2dd624001ee20f79",
            "Registered Build 5 source manifest changed")
    sources = {}
    for entry in manifest.read_text().splitlines():
        expected, name = entry.split(maxsplit=1)
        digest = sha(root / name)
        require(digest == expected, "Registered Build 5 input changed: " + name)
        sources[name] = digest
    return dict(hardware_profile="flex-sram-512", top_module=project["top_module"],
                clock_hz=project["clock_hz"], tiles=project["tiles"],
                source_sha256=sources, physical_flow_rerun=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    print(json.dumps(verify_current(parser.parse_args().root), indent=2, sort_keys=True))
