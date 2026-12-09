# SPDX-License-Identifier: Apache-2.0
"""Optimized Python must not disable the portable evidence acceptance checks."""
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


class OptimizedEvidence(unittest.TestCase):
    def test_corrupt_plan_rejected_under_optimization(self):
        archive=Path(__file__).resolve().parents[1]/'results/short_pulse_repair_evidence.tar.gz'
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/'changed.tar.gz'
            with tarfile.open(archive,'r:gz') as source:
                members={m.name:(m,source.extractfile(m).read()) for m in source.getmembers()}
            name='short-pulse-repair/plan.json'; info,raw=members[name]
            plan=json.loads(raw); plan['cases'][0]['pulse_width_clocks']+=1
            raw=(json.dumps(plan,indent=2)+'\n').encode(); members[name]=(info,raw)
            index_name='short-pulse-repair/observation-packet-index.json'
            info,index_raw=members[index_name]; index=json.loads(index_raw)
            # Keep packet inventory internally consistent so the independent
            # frozen-plan check, formerly an assert, must reject the change.
            index['files']['plan.json']={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
            members[index_name]=(info,(json.dumps(index,indent=2)+'\n').encode())
            with tarfile.open(changed,'w:gz') as destination:
                for name,(info,raw) in members.items():
                    info.size=len(raw); destination.addfile(info,io.BytesIO(raw))
            result=subprocess.run([sys.executable,'-O','-B','-m','experiments.short_pulse_repair.evidence','verify',str(changed),
                '--output',str(Path(temp)/'report.json')],env={**os.environ,'PYTHONOPTIMIZE':'1'},capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('plan drift',result.stderr)
            self.assertFalse((Path(temp)/'report.json').exists())


if __name__=='__main__': unittest.main()
