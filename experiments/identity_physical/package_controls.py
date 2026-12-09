#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise portable verification and tamper rejection on a disposable restore.

Changes only restored copies, retaining their original bytes in memory and
restoring them in a finally block. Never pass the original candidate tree.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restored', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, manifest = args.restored.resolve(), args.manifest.resolve()
    verifier = root / 'verifier/package_identity_supplement.py'
    spec = importlib.util.spec_from_file_location('portable', verifier)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    output = module.new_directory(args.output)
    # Install the guard after the standalone stdlib-only verifier is imported.
    # Both file reads and writes elsewhere become failures, even if a sibling
    # checkout happens to remain available on this machine.
    child = '''
import importlib.util,json,sys
from pathlib import Path
root,manifest=Path(sys.argv[1]),Path(sys.argv[2])
spec=importlib.util.spec_from_file_location('portable',root/'verifier/package_identity_supplement.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
accesses=[]
def guard(event,args):
 if event=='open' and isinstance(args[0],(str,bytes)):
  path=Path(args[0]).absolute()
  if not(path==manifest or path==root or root in path.parents):
   raise RuntimeError('Unexpected external file access: '+str(path))
  accesses.append(str(path))
sys.addaudithook(guard)
result=m.verify_restored(root,manifest)
result.update(read_accesses=len(accesses),all_reads_within_restored_tree_or_published_manifest=True)
print(json.dumps(result))
'''
    (output / 'offline-child.py').write_text(child)
    command = [sys.executable, '-B', '-c', child, str(root), str(manifest)]
    proc = subprocess.run(command, cwd=output, capture_output=True, text=True)
    (output / 'offline.stdout').write_text(proc.stdout)
    (output / 'offline.stderr').write_text(proc.stderr)
    module.require(proc.returncode == 0, 'offline read guard failed')
    offline = json.loads(proc.stdout)
    module.require(offline['status'] == 'passed', 'offline qualification failed')
    files = module.decode(manifest.read_bytes())['files']
    targets = [
        'candidate/' + module.FULL + 'runs/candidate/final/nl/tt_um_stephen_ebert_flex.nl.v',
        'candidate/' + module.PRECHECK + 'tools/precheck/reports/results.xml',
        next(n for n in sorted(files) if n.startswith('candidate/' + module.GATES +
             'gate-regression/default/') and n.endswith('.vcd')),
    ]
    controls = []
    for index, name in enumerate(targets):
        path = root / name
        original = path.read_bytes()
        module.require(hashlib.sha256(original).hexdigest() == files[name]['sha256'], 'original bytes differ')
        altered = bytes([original[0] ^ 1]) + original[1:]
        (output / ('altered-%02d.bin' % index)).write_bytes(altered)
        try:
            path.write_bytes(altered)
            try:
                module.verify_restored(root, manifest)
            except ValueError as exc:
                error = str(exc)
                module.require(error == 'restored bytes differ: ' + name, 'wrong rejection: ' + error)
            else:
                raise ValueError('tamper falsely accepted: ' + name)
            controls.append(dict(path=name, original_sha256=files[name]['sha256'],
                altered_sha256=hashlib.sha256(altered).hexdigest(), rejected=True, error=error))
        finally:
            path.write_bytes(original)
            module.require(module.sha(path) == files[name]['sha256'], 'failed to restore original')
    final = module.verify_restored(root, manifest)
    result = dict(schema='buscraft-identity-package-controls-v1', status='passed',
        verifier_sha256=module.sha(verifier), manifest_sha256=module.sha(manifest),
        controls_source_sha256=module.sha(Path(__file__)), offline=offline, tamper_controls=controls,
        final_restored_check=final, scope='Integrity controls on disposable restored copies; no new CAD/simulation.')
    (output / 'result.json').write_bytes(module.encode(result))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
