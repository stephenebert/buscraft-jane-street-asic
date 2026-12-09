#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Copy the qualified build-4 source and its port description to a fresh directory."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_buscraft_build import verify
from tools.check_flex_submission import sha


def prepare(output, historical=False):
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError('use a fresh output directory')
    receipt = verify(ROOT)
    sources = receipt['archived_hook_build']['source_sha256'] if historical else receipt['source_sha256']
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        project = Path(tmp) / 'project'
        for name, digest in sources.items():
            dest = project / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if historical and name == 'src/config.json':
                config = json.loads((ROOT / name).read_text())
                del config['PNR_SDC_FILE'], config['SIGNOFF_SDC_FILE']
                dest.write_text(json.dumps(config, indent=2, sort_keys=True) + '\n')
            else:
                shutil.copyfile(ROOT / name, dest)
            if sha(dest) != digest:
                raise ValueError('Staged file differs from qualified input: ' + name)
        manifest = dict(profile='edge-shift-v1', source_sha256=sources,
                        hardware_identity=receipt['hardware_identity'])
        (project / 'source-receipt.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
        project.rename(output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--historical', action='store_true', help='Stage the earlier build 4 config')
    args = parser.parse_args()
    print(prepare(args.output, args.historical))
