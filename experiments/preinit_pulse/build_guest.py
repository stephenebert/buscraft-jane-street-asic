# SPDX-License-Identifier: Apache-2.0
"""Build the timeout-only guest inside the fixed offline ARM64 runtime.

Mount this checkout read-only at /work and a new output directory at /out.
"""
import difflib, hashlib, json, platform, subprocess
from pathlib import Path
root=Path('/work'); output=Path('/out')
if not output.is_dir() or any((output/name).exists() for name in ('guest','build-receipt.json')):
    raise SystemExit('mount a new output directory at /out')
runtime='sha256:001a5f02271f00a6b9dc994eac27a76957695e1c2fa6b195137a0df80e32a97e'
original=root/'experiments/short_pulse_linux/guest.c'; source=root/'experiments/preinit_pulse/guest.c'
names=['experiments/preinit_pulse/guest.c','experiments/short_pulse_linux/guest.c','experiments/linux_physical_profile/outputs.c','experiments/linux_integration/guest_protocol.h']
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
hashes={name:sha(root/name) for name in names}
command=['gcc','-static','-O2','-Wall','-Wextra','-Werror',str(source),str(root/'experiments/linux_physical_profile/outputs.c'),'-Wl,--wrap=ioctl','-o',str(output/'guest')]
version=subprocess.check_output(['gcc','--version'],text=True)
result=subprocess.run(command,text=True,capture_output=True)
(output/'build.log').write_text(result.stdout+result.stderr)
unchanged=hashes=={name:sha(root/name) for name in names}
difference=''.join(difflib.unified_diff(original.read_text().splitlines(keepends=True),source.read_text().splitlines(keepends=True),fromfile=str(original.relative_to(root)),tofile=str(source.relative_to(root))))
receipt=dict(schema='preinit-linux-guest-build-v1',status='passed' if result.returncode==0 and unchanged else 'failed',runtime_image=runtime,command=command,exit_code=result.returncode,gcc_version=version,architecture=platform.machine(),source_sha256=sha(source),original_source_sha256=sha(original),sources=hashes,sources_unchanged=unchanged,exact_source_diff=difference,guest_sha256=sha(output/'guest') if result.returncode==0 else None,change='Infrastructure wall-clock guard only:120000ms to3600000ms; query count, simulated query quantum, polling, driver and kernel unchanged.',network='none',executed_dut=False)
(output/'build-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
(output/'source.diff').write_text(difference)
print(json.dumps({k:receipt[k] for k in ['status','guest_sha256','source_sha256','original_source_sha256','architecture','sources_unchanged']}))
raise SystemExit(result.returncode or int(not unchanged))
