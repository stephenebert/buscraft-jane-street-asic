# SPDX-License-Identifier: Apache-2.0
"""Build one-line error-status validation repair against read-only kernel build."""
import difflib,hashlib,json,shutil,subprocess
from pathlib import Path
root=Path('/work');out=Path('/out');src=root/'experiments/stalled_host_linux/kernel_fixture.c';old=root/'experiments/race_window/kernel_fixture.c'
original=old.read_text();before='packet.irq > 1 || (packet.op == LI_OP_XFER && packet.status > packet.count))';after='packet.irq > 1 || (packet.op == LI_OP_XFER && packet.status >= 0 && (u32)packet.status > packet.count))'
if not (original == src.read_text() or
        (original.count(before) == 1 and original.replace(before, after) == src.read_text())):
    raise RuntimeError('unexpected fixture changes')
build=out/'fixture-source/stalled_host_linux';build.mkdir(parents=True,exist_ok=False)
for name in ('kernel_fixture.c','Kbuild'):shutil.copy2(root/'experiments/stalled_host_linux'/name,build/name)
headers=out/'fixture-source/linux_integration';headers.mkdir();shutil.copy2(root/'experiments/linux_integration/guest_protocol.h',headers/'guest_protocol.h')
command=['make','-C','/kernel-work/build','ARCH=arm64','M='+str(build),'modules']
r=subprocess.run(command,text=True,capture_output=True);(out/'fixture-build.log').write_text(r.stdout+r.stderr)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
if r.returncode==0:shutil.copy2(build/'kernel_fixture.ko',out/'kernel_fixture.ko')
diff=''.join(difflib.unified_diff(original.splitlines(keepends=True),src.read_text().splitlines(keepends=True),fromfile='experiments/race_window/kernel_fixture.c',tofile='experiments/stalled_host_linux/kernel_fixture.c'))
receipt=dict(schema='stalled-host-linux-fixture-build-v1',command=command,exit_code=r.returncode,sources={str(p.relative_to(root)):sha(p) for p in (src,old,root/'experiments/stalled_host_linux/Kbuild',root/'experiments/linux_integration/guest_protocol.h')},kernel_image_sha256=sha('/kernel-work/build/arch/arm64/boot/Image'),kernel_config_sha256=sha('/kernel-work/build/.config'),source_diff=diff,fixture_sha256=sha(out/'kernel_fixture.ko') if r.returncode==0 else None,kernel_build_access='read-only',purpose='Allow negative transport errors instead of treating them as unsigned overlarge counts.')
(out/'fixture-build.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2));raise SystemExit(r.returncode)
