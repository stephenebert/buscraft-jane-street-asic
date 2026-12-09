# SPDX-License-Identifier: Apache-2.0
"""Portable verification keeps its acceptance checks under optimized Python."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'results/both_edge_repair_evidence.tar.gz'
ARCHIVE_SHA256 = 'fb923a27f428099036e4588730a59acb73a36f6fbe8605159d414226d9172c41'


def historical_verifier(destination):
    """Run the old checker in its pinned source checkout, not against new RTL tools."""
    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError('historical test fixture archive differs')
    with tarfile.open(ARCHIVE, 'r:gz') as tar:
        prefix = 'both-edge-repair/sources/'
        for member in tar.getmembers():
            if not member.name.startswith(prefix):
                continue
            relative = Path(member.name[len(prefix):])
            if not member.isfile() or relative.is_absolute() or '..' in relative.parts:
                raise ValueError('unsafe historical source fixture')
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
        relative = Path('experiments/both_edge_repair/evidence.py')
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(tar.extractfile('both-edge-repair/post-run-sources/' + relative.as_posix()).read())
        index = json.load(tar.extractfile('both-edge-repair/observation-packet-index.json'))
        if hashlib.sha256(target.read_bytes()).hexdigest() != index['verifier_sha256']:
            raise ValueError('historical verifier fixture differs')
    return target


class BothEdgePacket(unittest.TestCase):
    def test_original_packet_passes_its_pinned_historical_verifier(self):
        with tempfile.TemporaryDirectory() as temp:
            verifier = historical_verifier(Path(temp) / 'source')
            output = Path(temp) / 'result.json'
            result = subprocess.run([sys.executable, '-B', str(verifier), 'verify', str(ARCHIVE),
                '--output', str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report['status'], 'passed')
            self.assertFalse(report['boot_binary_bytes_rechecked'])

    def test_reindexed_corrupt_plan_rejected_with_optimization(self):
        archive=ARCHIVE
        with tempfile.TemporaryDirectory() as temp:
            verifier = historical_verifier(Path(temp) / 'source')
            with tarfile.open(archive,'r:gz') as tar:
                entries={m.name:(m,tar.extractfile(m).read()) for m in tar.getmembers()}
            key='both-edge-repair/plan.json';info,raw=entries[key]
            plan=json.loads(raw);plan['cases'][0]['pulse_width_clocks']+=1
            raw=(json.dumps(plan,indent=2)+'\n').encode();entries[key]=(info,raw)
            index_key='both-edge-repair/observation-packet-index.json';info,index_raw=entries[index_key]
            index=json.loads(index_raw)
            index['files']['plan.json']=dict(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
            entries[index_key]=(info,(json.dumps(index,indent=2)+'\n').encode())
            altered=Path(temp)/'altered.tar.gz'
            with tarfile.open(altered,'w:gz') as tar:
                for info,raw in entries.values():info.size=len(raw);tar.addfile(info,io.BytesIO(raw))
            result=subprocess.run([sys.executable,'-O','-B',str(verifier),'verify',str(altered),
                '--output',str(Path(temp)/'result.json')],env={**os.environ,'PYTHONOPTIMIZE':'1'},capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('plan drift',result.stderr)
            self.assertFalse((Path(temp)/'result.json').exists())


if __name__=='__main__':unittest.main()
