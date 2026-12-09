# SPDX-License-Identifier: Apache-2.0
"""Observer controls, separate from the real Linux executions.

These synthetic strings prove acceptance rejects specific observation losses.
They do not substitute for the archived Linux/RTL end-to-end cases.
"""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('sensor_path_audit',ROOT/'experiments/application_sensor_paths/audit.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


def transcript(case, words):
    lines=['MAX31855_LINUX_BEGIN','MX_BINDING spi_id=max31855k driver=maxim_thermocouple mode=0 speed_hz=156250']
    for name,value in {'in_temp_scale':'250','in_temp_ambient_scale':'62.500000',
                       'buffer0/in_temp_type':'be:s14/16>>2','buffer0/in_temp_ambient_type':'be:s12/16>>4',
                       'buffer0/in_temp_en':'1','buffer0/in_temp_ambient_en':'1','buffer0/in_timestamp_en':'0'}.items():
        lines.append(f'MX_META {name}={value}')
    lines+=['MX_PHASE direct','MX_DIRECT channel=temp errno=0 value=101','MX_DIRECT channel=temp_ambient errno=0 value=320',
            'MX_PHASE raw']+[f'MX_RAW index={i} bytes=01941400' for i in range(3)]
    lines+=['MX_PHASE generic','MX_GENERIC_ENABLE_BARRIER']
    for i,w in enumerate(words):
        lines += [f'MX_REQUEST SPI {i+1} 4',f'MX_RESPONSE DATA {i+1} 0 {w}']
    lines+=['MX_GENERIC_BEGIN']
    if case['injection']!='none':
        lines.append(f'MX_INJECT read={case["injection"]} count=4')
    lines+=case['display_rows']
    diagnostic={'ZERO':'bytes=0 error=61 raw=','PARTIAL':'bytes=3 error=74 raw=019414','EIO':'bytes=-1 error=5 raw='}
    if case['injection'] in diagnostic:
        lines.append('MAX31855_PARTIAL_SCAN_OR_READ_ERROR '+diagnostic[case['injection']])
    n=len(words)
    lines += [f'MX_GENERIC_END exit={case["exit"]} signal=0','MX_GENERIC_CLEANUP buffer_enabled=0',
              f'MX_STATE started={n} completed={n} errors=0 busy=0 last_status=0','MX_COMPLETE','GUEST_EXIT=0','MAX31855_LINUX_END']
    return '\n'.join(lines)+'\n'


class SensorPathObserverControls(unittest.TestCase):
    def setUp(self):
        self.plan=audit.load_plan()
        self.case=copy.deepcopy(self.plan['cases'][0])
        self.words=audit.words_for(self.plan,self.case)
        self.good=transcript(self.case,self.words)

    def inspect(self,text,case=None,words=None):
        return audit.audit_console(text,case or self.case,words or self.words)

    def test_known_sequence(self):
        self.assertTrue(self.inspect(self.good)['passed'])

    def test_lost_recovery_row(self):
        self.assertFalse(self.inspect(self.good.replace(self.case['display_rows'][2]+'\n',''))['passed'])

    def test_stale_fault_after_recovery(self):
        broken=self.good.replace(self.case['display_rows'][2],self.case['display_rows'][1])
        self.assertFalse(self.inspect(broken)['passed'])

    def test_reordered_frames(self):
        broken=self.good.replace('MX_RESPONSE DATA 6 0 01941400','MX_RESPONSE DATA 6 0 01951401')
        self.assertFalse(self.inspect(broken)['passed'])

    def test_double_scale_regression(self):
        broken=self.good.replace('thermocouple_mC=1250000.0000','thermocouple_mC=312500000.0000')
        self.assertFalse(self.inspect(broken)['passed'])

    def test_unclosed_buffer(self):
        self.assertFalse(self.inspect(self.good.replace('buffer_enabled=0','buffer_enabled=1'))['passed'])

    def test_retries_keep_requested_count(self):
        for case in self.plan['cases'][2:4]:
            with self.subTest(case=case['name']):
                words=audit.words_for(self.plan,case);text=transcript(case,words)
                self.assertTrue(self.inspect(text,case,words)['passed'])
                self.assertFalse(self.inspect(text.replace(case['display_rows'][-1]+'\n',''),case,words)['passed'])

    def test_fatal_read_cleanup_and_no_stale_temperature(self):
        for case in self.plan['cases'][4:]:
            with self.subTest(case=case['name']):
                words=audit.words_for(self.plan,case);text=transcript(case,words)
                self.assertTrue(self.inspect(text,case,words)['passed'])
                self.assertFalse(self.inspect(text.replace('MX_GENERIC_END',self.case['display_rows'][0]+'\nMX_GENERIC_END'),case,words)['passed'])
                self.assertFalse(self.inspect(text.replace('buffer_enabled=0','buffer_enabled=1'),case,words)['passed'])

    def test_fatal_exit_must_not_be_normal(self):
        case=self.plan['cases'][4];words=audit.words_for(self.plan,case)
        self.assertFalse(self.inspect(transcript(case,words).replace('exit=195','exit=1'),case,words)['passed'])

    def test_missing_injection_marker_is_not_a_control(self):
        case=self.plan['cases'][2];words=audit.words_for(self.plan,case)
        text=transcript(case,words).replace('MX_INJECT read=EAGAIN count=4\n','')
        self.assertFalse(self.inspect(text,case,words)['passed'])

if __name__=='__main__':
    unittest.main()
