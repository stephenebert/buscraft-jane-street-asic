#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read-only checks and temporary altered-dependency controls; no DUT runs."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.check_race_window_dependencies import verify


def overlay(source, destination, replacements):
    """Symlink untouched branches, materialize only explicit replacement paths."""
    destination.mkdir()
    for item in source.iterdir():
        tail = {Path(*path.parts[1:]): value for path, value in replacements.items()
                if path.parts[0] == item.name and len(path.parts) > 1}
        direct = replacements.get(Path(item.name))
        if direct is not None:
            (destination/item.name).write_bytes(direct)
        elif tail:
            overlay(item, destination/item.name, tail)
        else:
            (destination/item.name).symlink_to(item, target_is_directory=item.is_dir())


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dependency-binding', type=Path, required=True)
    p.add_argument('--artifacts', type=Path, required=True)
    p.add_argument('--runtime-image', required=True)
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a=p.parse_args()
    if a.output.exists(): raise ValueError('refusing existing report')
    binding, artifacts, matrix = a.dependency_binding.resolve(), a.artifacts.resolve(), a.matrix.resolve()
    baseline=verify(binding, artifacts, a.runtime_image, matrix)
    rejected=[]
    def reject(name, call):
        try: call()
        except (ValueError,KeyError) as error:
            rejected.append(dict(name=name,rejected=True,reason=str(error)))
        else: raise AssertionError('altered dependencies accepted: '+name)
    reject('different runtime image',lambda:verify(binding,artifacts,'sha256:'+'0'*64,matrix))
    with tempfile.TemporaryDirectory(prefix='race-window-dependency-controls-') as directory:
        temp=Path(directory)
        wrong_binary=artifacts/'driver-modules/complete_fix/pinctrl-mcp23s08.ko'
        overlay(artifacts,temp/'binary',{Path('driver-modules/old/pinctrl-mcp23s08.ko'):wrong_binary.read_bytes()})
        reject('complete repair module mislabeled old',lambda:verify(binding,temp/'binary',a.runtime_image,matrix))
        wrong_source=artifacts/'upstream/complete_fix/pinctrl-mcp23s08.c'
        overlay(artifacts,temp/'source',{Path('upstream/old/pinctrl-mcp23s08.c'):wrong_source.read_bytes()})
        reject('complete repair source mislabeled old',lambda:verify(binding,temp/'source',a.runtime_image,matrix))
        receipt=json.loads(binding.read_text());receipt['linux_report_sha256']='0'*64
        overlay(binding.parent,temp/'binding',{Path('completion.json'):(json.dumps(receipt)+'\n').encode()})
        reject('unbound Linux release report',lambda:verify(temp/'binding/completion.json',artifacts,a.runtime_image,matrix))
        changed=json.loads((matrix/'input-binaries.json').read_text());changed['kernel_sha256']='0'*64
        overlay(matrix,temp/'matrix',{Path('input-binaries.json'):(json.dumps(changed)+'\n').encode()})
        reject('saved run differs from accepted dependencies',lambda:verify(binding,artifacts,a.runtime_image,temp/'matrix'))
    result=dict(schema='race-window-dependency-controls-v1',status='passed',
                accepted_dependency_completion_sha256=baseline['dependency_completion_sha256'],
                accepted_input_binaries_sha256=baseline['matrix_association']['input_binaries_sha256'],
                checker_sha256=baseline['checker_sha256'],rejected_count=len(rejected),controls=rejected,
                scope='Temporary dependency substitutions; no original input or DUT execution modified.')
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],rejected_count=len(rejected))))


if __name__=='__main__': main()
