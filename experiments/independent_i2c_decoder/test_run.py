# SPDX-License-Identifier: Apache-2.0
import unittest
from experiments.independent_i2c_decoder.run import projection, external_events, differences, vcd


class PublicPinConversionTests(unittest.TestCase):
    def test_uses_declared_physical_route(self):
        rows=[dict(t_ps=0,uio_in=0x50,sda=1,scl=1),dict(t_ps=5000,uio_in=0x10,sda=0,scl=1)]
        self.assertEqual(projection(rows,[6,4,1,7]),[(0,1,1),(5000,1,0)])
        with self.assertRaisesRegex(ValueError,'aliases disagree'):
            projection(rows,[0,1,2,3])

    def test_rejects_alias_and_port_disagreement(self):
        with self.assertRaisesRegex(ValueError,'aliases disagree'):
            projection([dict(t_ps=0,uio_in=3,sda=0,scl=1)],[0,1,2,3])

    def test_rejects_two_transitions_in_one_sample(self):
        rows=[dict(t_ps=0,uio_in=3,sda=1,scl=1),dict(t_ps=10,uio_in=2,sda=0,scl=1)]
        with self.assertRaisesRegex(ValueError,'collide'):
            projection(rows,[0,1,2,3])

    def test_preserves_vcd_time_without_merging_channels(self):
        text=vcd([(3,1,1),(5001,1,0),(6001,0,0)],7001)
        self.assertIn('#5001\n0"\n#6001\n0!',text)
        self.assertTrue(text.endswith('#7001\n'))

    def test_parser_preserves_nack_and_direction(self):
        text='10-10 i2c-1: Start repeat\n30-40 i2c-1: Read\n20-30 i2c-1: Address read: 20\n40-50 i2c-1: NACK\n'
        events=external_events(text)
        self.assertEqual([e['kind'] for e in events],['repeat_start','address_read','direction','ack'])
        self.assertEqual([e['value'] for e in events],[None,32,1,1])

    def test_unknown_warning_is_not_silently_dropped(self):
        with self.assertRaisesRegex(ValueError,'warning'):
            external_events('10-20 i2c-1: unexpected signal\n')

    def test_missing_external_record_is_a_disagreement(self):
        expected=[dict(sample=10,kind='stop',value=None)]
        self.assertEqual(len(differences(expected,[])),1)


class RestorationControlTests(unittest.TestCase):
    """Repack real evidence with internally consistent but invalid control claims."""

    def damaged_packet(self, mode, destination):
        import copy
        import json
        import tarfile
        from tools.independent_i2c_evidence import ROOT, encoded, sha
        import io
        original=json.loads((ROOT/'results/independent_i2c_review.json').read_text())
        record=copy.deepcopy(original)
        with tarfile.open(ROOT/'results'/record['evidence']['archive']) as tar:
            content={m.name:tar.extractfile(m).read() for m in tar if m.isfile() and m.name!='manifest.json'}
        if mode=='omitted':
            record['controls'].pop()
        elif mode=='duplicate':
            record['controls'][2]=copy.deepcopy(record['controls'][0])
        else:
            # Substitute the clean external annotation stream, while claiming the
            # deliberately corrupted input still exposed a nonzero difference.
            case=next(r for r in record['results'] if r['id'].startswith('original-good-lifetime-full_target'))
            prefix='controls/data-bit/'
            content[prefix+'sigrok.txt']=content['cases/'+case['id']+'/sigrok.txt']
            comparison=json.loads(content[prefix+'comparison.json'])
            comparison['actual']=comparison['expected']
            comparison['differences']=[]
            content[prefix+'comparison.json']=encoded(comparison)
            record['controls'][0]['differences']=0
            record['controls'][0]['sigrok_sha256']=sha(content[prefix+'sigrok.txt'])
        content['summary.json']=encoded({k:v for k,v in record.items() if k!='evidence'})
        manifest={name:dict(bytes=len(data),sha256=sha(data)) for name,data in content.items()}
        archive=destination/'altered.tar.gz'
        with tarfile.open(archive,'w:gz') as tar:
            for name,data in [('manifest.json',encoded(manifest)),*content.items()]:
                info=tarfile.TarInfo(name);info.size=len(data);info.mtime=0
                tar.addfile(info,io.BytesIO(data))
        record['evidence']=dict(archive=archive.name,bytes=archive.stat().st_size,
                                sha256=sha(archive.read_bytes()),files=len(manifest))
        summary=destination/'summary.json';summary.write_bytes(encoded(record))
        return summary

    def test_omitted_control_is_rejected(self):
        self.check_rejection('omitted','control inventory')

    def test_duplicate_control_is_rejected(self):
        self.check_rejection('duplicate','control inventory')

    def test_zero_difference_is_not_detection(self):
        self.check_rejection('zero','control was not detected')

    def check_rejection(self,mode,message):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tools.independent_i2c_evidence import verify
        with TemporaryDirectory() as temporary:
            summary=self.damaged_packet(mode,Path(temporary))
            with self.assertRaisesRegex(ValueError,message):
                verify(summary)


if __name__=='__main__':
    unittest.main()
