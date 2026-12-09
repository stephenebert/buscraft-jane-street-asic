# SPDX-License-Identifier: Apache-2.0
import unittest
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from experiments.short_pulse_repair.acceptance import compare, controls, EXPECTED


class SequenceAcceptance(unittest.TestCase):
    def test_controls(self):
        result=controls()
        self.assertEqual(len(result['rejected']),7)
        self.assertEqual(len(result['accepted']),9)
        self.assertEqual(len(result['report_corruptions']),6)

    def test_consistent_mask_cannot_hide_wrong_order(self):
        self.assertEqual(sum(set(1 << x for x in [1,2])),sum(set(1 << x for x in [2,1])))
        self.assertTrue(compare('both-1800us',[1,2]))
        self.assertFalse(compare('both-1800us',[2,1]))

    def test_invalid_id_or_type_rejected(self):
        for name,value in [('unknown',[1]),('both-1500us',[True]),('both-1500us',[3]),('both-1500us',(2,))]:
            with self.assertRaises(ValueError): compare(name,value)

    def test_command_exit_codes_preserve_unmet_requirements(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); report=dict(status='qualified',qualified_cases=18,cases=[])
            for case_id,sequence in EXPECTED.items():
                for variant in ('complete_fix','capture_fix'):
                    path=root/'matrix'/(variant+'-'+case_id); path.mkdir(parents=True)
                    raw=''.join(f'LI_EVENT id={edge} timestamp={n+1}\n' for n,edge in enumerate(sequence)).encode()
                    (path/'console.log').write_bytes(raw)
                    report['cases'].append(dict(case_id=case_id,variant=variant,actual_event_ids=sequence,
                        evidence_sha256={'console.log':hashlib.sha256(raw).hexdigest()}))
            def run(name):
                (root/'audit.json').write_text(json.dumps(report))
                return subprocess.run([sys.executable,'-B','-m','experiments.short_pulse_repair.acceptance',str(root),
                    '--output',str(root/(name+'.json'))],capture_output=True,text=True).returncode
            self.assertEqual(run('valid'),0)
            case=next(c for c in report['cases'] if c['variant']=='capture_fix' and c['case_id']=='both-1800us')
            case['actual_event_ids']=[2,1]
            raw=b'LI_EVENT id=2 timestamp=1\nLI_EVENT id=1 timestamp=2\n'
            (root/'matrix/capture_fix-both-1800us/console.log').write_bytes(raw)
            case['evidence_sha256']['console.log']=hashlib.sha256(raw).hexdigest()
            self.assertEqual(run('unmet'),2)
            report['status']='qualification_failed'
            self.assertEqual(run('unqualified'),1)


if __name__=='__main__': unittest.main()
