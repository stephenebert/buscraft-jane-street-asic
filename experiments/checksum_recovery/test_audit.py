# SPDX-License-Identifier: Apache-2.0
"""Independent reference vectors and evidence-corruption regression guards."""
import copy
import csv
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from experiments.checksum_recovery import audit, run
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from historical_rtl_fixture import byteops40_source


class HardwareIdentityTests(unittest.TestCase):
    def sources(self, adopted=True):
        sources = dict(run.FROZEN)
        sources.update({run.RETAINED_CORE: run.FROZEN['src/flex_core.v'], run.CANDIDATE_CORE: run.CORE})
        if adopted:
            sources['src/flex_core.v'] = run.CORE
        return sources

    def test_only_exact_old_or_adopted_production_is_accepted(self):
        for adopted in (False, True):
            source = self.sources(adopted)
            result = run.hardware_binding(source)
            self.assertEqual(result['frozen_rtl_hashes'], run.FROZEN)
            self.assertEqual(result['production_rtl_hashes'], {n: source[n] for n in run.FROZEN})
            self.assertEqual(result['compiled_core_sha256'], run.CORE)
            self.assertEqual(result['retained_core']['sha256'], run.FROZEN['src/flex_core.v'])
            self.assertEqual(result['production_rtl_hashes'] != result['frozen_rtl_hashes'], adopted)

    def test_unknown_changed_or_missing_hardware_source_is_rejected(self):
        for name in self.sources():
            with self.subTest(name=name):
                changed = self.sources(); changed[name] = '0' * 64
                with self.assertRaises(ValueError): run.hardware_binding(changed)
                omitted = self.sources(); omitted.pop(name)
                with self.assertRaisesRegex(ValueError, 'inventory incomplete'): run.hardware_binding(omitted)

    def test_retained_adopted_sources_keep_frozen_reference_separate(self):
        sources = {n: run.sha(byteops40_source(n) if n in
                   ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
                   else run.ROOT/n) for n in self.sources()}
        binding = run.hardware_binding(sources)
        self.assertEqual(binding['production_rtl_hashes']['src/flex_core.v'], run.CORE)
        self.assertNotEqual(binding['frozen_rtl_hashes']['src/flex_core.v'], run.CORE)


class AuditTests(unittest.TestCase):
    def test_literal_check_vectors(self):
        for algorithm,wanted in [('sum8',0xdd),('crc8_smbus',0xf4),('crc8_maxim',0xa1)]:
            self.assertEqual(audit.checksum(list(b'123456789'),algorithm),wanted)
            self.assertEqual(audit.checksum([0]*4,algorithm),0)
        self.assertEqual(audit.checksum([0xff,2], 'sum8'),1)
        for data,algorithm in [([], 'sum8'),([True], 'sum8'),([256], 'sum8'),([1], 'crc16')]:
            with self.assertRaises(ValueError): audit.checksum(data,algorithm)

    def test_exact_prospective_case_inventory(self):
        cases=audit.expected_case_specs('full',4)
        self.assertEqual(len(cases),243)
        self.assertEqual({kind:sum(c['kind']==kind for c in cases) for kind in
                         ('valid','abort','watchdog','restart','idle','startup_selected')},
                         dict(valid=122,abort=111,watchdog=4,restart=4,idle=1,startup_selected=1))
        self.assertEqual(len(audit.expected_case_ids('values',1)),257)
        self.assertEqual(len(audit.expected_case_ids('boundary',9)),5)
        self.assertEqual(len(audit.expected_case_ids('boundary',255)),4)

    def test_missing_or_weakened_cases_reject(self):
        original=dict(suite='full',length=4,algorithm='sum8',cases=audit.expected_case_specs('full',4))
        self.assertTrue(audit.case_inventory_matches(original,4,'sum8'))
        for mutation in ('empty','missing','duplicate','reordered','reply-off','kind','literal','offset'):
            value=copy.deepcopy(original)
            if mutation=='empty':value['cases']=[]
            elif mutation=='missing':value['cases'].pop()
            elif mutation=='duplicate':value['cases'][-1]=value['cases'][0]
            elif mutation=='reordered':value['cases'][1:3]=reversed(value['cases'][1:3])
            elif mutation=='reply-off':value['cases'][1]['check_reply']=False
            elif mutation=='kind':value['cases'][1]['kind']='abort'
            elif mutation=='literal':value['cases'][1]['payload']=[1]*4
            else:
                next(c for c in value['cases'] if c['name']=='boundary-0-25')['abort_offset_ns']=825
            with self.subTest(mutation=mutation):
                self.assertFalse(audit.case_inventory_matches(value,4,'sum8'))

    def test_actual_clock_and_complete_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'clock.csv'
            path.write_text('time_ps\n'+''.join(str(12500+i*25000)+'\n' for i in range(200)))
            self.assertEqual(audit.clock_coverage(path,40_000_000,5_000_000)['edges'],200)
            for hz,end in [(20_000_000,5_000_000),(40_000_000,6_000_000),(40_000_000,4_000_000)]:
                with self.assertRaises(ValueError):audit.clock_coverage(path,hz,end)
            path.write_text('time_ps\n'+''.join(str(12500+i*25000)+'\n' for i in range(100)))
            with self.assertRaises(ValueError):audit.clock_coverage(path,40_000_000,5_000_000)

    def test_host_capture_rejects_extra_service_and_peer_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            meta=dict(spi_engine=0,alone=False,stimulus_epoch_ps=1_000_000,restart_actions=1)
            schedule=dict(host_actions=[dict(name='restart-x',time_ns=1000,engine=0,operation='stop-start',window_ns=16000)],
                          cases=[dict(name='restart-x',kind='restart',start_ns=1000,end_ns=17000)])
            commands=[(100,1,0,1),(200,1,1,0),(300,1,2,3),
                      (2_000_100,0,0,0),(2_000_200,0,1,0),(2_000_300,0,2,3),
                      (2_000_400,0,0,1),(2_000_500,0,1,0),(2_000_600,0,2,3)]
            def prepare(rows):
                toggle=0;trace=[dict(time_ps=0,host=0)]
                for t,e,transport,nibble in rows:
                    toggle^=1
                    trace.append(dict(time_ps=t,host=nibble<<4|e<<3|transport<<1|toggle))
                with (folder/'host.csv').open('w') as f:
                    writer=csv.writer(f);writer.writerow(['time_ps','engine','transport','nibble']);writer.writerows(rows)
                return SimpleNamespace(rows=trace)
            (folder/'actions.csv').write_text('action_id,start_ps,end_ps,engine,alone,status_before,status_after\n0,2000000,2000700,0,0,80,20\n')
            trace=prepare(commands)
            self.assertEqual(audit.host_observation(folder,meta,schedule,trace)['selected_restarts'],1)
            for changed in (commands+[(3_000_000,0,0,0)], commands[:3]+[(t,1,tr,n) for t,e,tr,n in commands[3:]]):
                trace=prepare(changed)
                with self.assertRaises(ValueError):audit.host_observation(folder,meta,schedule,trace)
            trace=prepare(commands)
            trace.rows[2]['host']^=16
            with self.assertRaises(ValueError):audit.host_observation(folder,meta,schedule,trace)

    def test_uart_decoder_requires_content_and_continuity(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'trace.csv'
            rows=[[0,1,1,255,255,32,0]]
            period=audit.UART_BIT_PS
            for frame in range(2):
                start=1000+frame*11*period
                bits=[0]+[(0xa5>>i)&1 for i in range(8)]+[1]
                rows.extend([[start+i*period,level,1,255,255,32,0] for i,level in enumerate(bits)])
            rows.append([23*period,1,1,255,255,32,0])
            def write(values):
                with path.open('w') as f:
                    writer=csv.writer(f);writer.writerow(['time_ps','pins','oe','ext','inputs','status','host'])
                    for row in values:writer.writerow([row[0]]+[format(v,'x') for v in row[1:]])
                return audit.Trace(path)
            self.assertTrue(audit.decode_uart(write(rows),0)['passed'])
            changed=copy.deepcopy(rows);changed[2][1]^=1
            self.assertFalse(audit.decode_uart(write(changed),0)['passed'])
            changed=copy.deepcopy(rows);changed[-1][0]=50*period
            self.assertFalse(audit.decode_uart(write(changed),0)['passed'])


if __name__=='__main__': unittest.main()
