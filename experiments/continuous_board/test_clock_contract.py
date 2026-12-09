# SPDX-License-Identifier: Apache-2.0
"""Fail closed on clock declarations that disagree with observable evidence."""
import copy
import importlib.util
import unittest
from pathlib import Path
from experiments.continuous_board.clock_contract import (DEFAULT,EXPERIMENTAL,expected,
    selected_rtl,check_identity,check_intervals,check_pwm_requests,check_deadline_case,check_execution)
from tools.uart_program import uart_program

ROOT=Path(__file__).resolve().parents[2]

class ClockContractTests(unittest.TestCase):
    def setUp(self):self.clock=expected(EXPERIMENTAL)
    def test_deployed_profiles_agree_with_independent_limits(self):
        spec=importlib.util.spec_from_file_location('reviewed_clock_profiles',ROOT/'demo/asic-bringup/clock_profiles.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        for name in (DEFAULT,EXPERIMENTAL):
            actual=module.profile(name);reviewed=expected(name)
            for key in ('clock_profile','frequency_hz','active_limit_us','watchdog_us','clocks_per_us','peer_uart_period_clocks'):
                self.assertEqual(actual[key],reviewed[key],key)
            self.assertEqual(actual['core_period_ns']*1000,reviewed['core_period_ps'])
    def test_clock_receipt_cannot_relabel_supported20_as_experimental40(self):
        receipt=dict(clock_profile=EXPERIMENTAL,frequency_hz=20_000_000,active_limit_us=24000)
        with self.assertRaises(AssertionError):check_identity(receipt,self.clock,active=True)
        receipt['frequency_hz']=40_000_000;receipt['active_limit_us']=50000
        with self.assertRaises(AssertionError):check_identity(receipt,self.clock,active=True)
        receipt['active_limit_us']=24000;check_identity(receipt,self.clock,active=True)
        for key in ('frequency_hz','active_limit_us'):
            wrong=dict(receipt);wrong[key]=float(wrong[key])
            with self.assertRaises(AssertionError):check_identity(wrong,self.clock)
        receipt.pop('active_limit_us')
        with self.assertRaises(KeyError):check_identity(receipt,self.clock)
    def test_actual_edge_cadence_distinguishes20_from40(self):
        pins=[dict(t_ps=0,edges=0,pwm=1,pico_oe=0,uio_oe=0),
              dict(t_ps=1_000_000,edges=40,pwm=1,pico_oe=0,uio_oe=0)]
        self.assertEqual(check_intervals(pins,self.clock),1)
        with self.assertRaises(AssertionError):check_intervals(pins,expected(DEFAULT))
        pins[1]['edges']=20
        with self.assertRaises(AssertionError):check_intervals(pins,self.clock)
        self.assertEqual(check_intervals(pins,expected(DEFAULT)),1)
    def test_pwm_request_cannot_only_change_the_receipt(self):
        rpc=[dict(request=dict(op='pwm',frequency=20_000_000,duty=32768,max_rp=133_000_000))]
        with self.assertRaises(AssertionError):check_pwm_requests(rpc,self.clock)
        rpc[0]['request']['frequency']=40_000_000
        self.assertEqual(len(check_pwm_requests(rpc,self.clock)),1)
    def test_deadline_is_exercised_before_hardware_watchdog(self):
        case=dict(before=dict(t_ps=0),delayed=dict(t_ps=24_100_000_000,rst_n=1,pwm=1,uo_out=0x20),
                  result=dict(state='invalid',event_seen=False,error='24 ms deadline'))
        check_deadline_case(case,self.clock)
        for key,value in [('t_ps',60_000_000_000),('uo_out',0x80)]:
            damaged=copy.deepcopy(case);damaged['delayed'][key]=value
            with self.assertRaises(AssertionError):check_deadline_case(damaged,self.clock)
        damaged=copy.deepcopy(case);damaged['result']['event_seen']=True
        with self.assertRaises(AssertionError):check_deadline_case(damaged,self.clock)
    def test_candidate_selection_is_explicit_and_preserves20_default(self):
        sources=('src/flex_core.v','src/flex_loader.v','src/flex_top.v')
        self.assertEqual(selected_rtl('flex-v3',sources),sources)
        actual=selected_rtl('flex-v3',sources,EXPERIMENTAL)
        self.assertEqual(actual[0],'experiments/hardware_extension/rtl/flex_core.v')
        with self.assertRaises(ValueError):selected_rtl('legacy-v1',sources,EXPERIMENTAL)
        with self.assertRaises(ValueError):selected_rtl('flex-v2',sources,EXPERIMENTAL)
    def test_compile_binding_rejects_old_core_or_old_oscillator(self):
        rtl=list(selected_rtl('flex-v3',('src/flex_core.v','src/flex_loader.v','src/flex_top.v'),EXPERIMENTAL))
        receipt=dict(clock_profile=EXPERIMENTAL,frequency_hz=40000000,core_period_ps=25000,compiled_rtl_sources=rtl)
        sources=dict.fromkeys(rtl,'hash')
        make='COMPILE_ARGS += -DBOARD_HALF_PERIOD_NS=12.5\nVERILOG_SOURCES = '+' '.join('/work/'+p for p in rtl)+'\n'
        check_execution(receipt,sources,make,self.clock)
        with self.assertRaises(AssertionError):check_execution(receipt,sources,make.replace('12.5','25.0'),self.clock)
        with self.assertRaises(AssertionError):check_execution(receipt,sources,make.replace('experiments/hardware_extension/rtl/flex_core.v','src/flex_core.v'),self.clock)
    def test_peer_uart_256_cycles_retains_6point4us_bits(self):
        # Decode the generated WAIT immediates independently of the generator.
        # OUT/SHIFT/LOOP overhead yields start+stop = WAIT+2, data = WAIT+3.
        for name,cycles in ((DEFAULT,128),(EXPERIMENTAL,256)):
            clock=expected(name);words=uart_program(b'BC',clock['peer_uart_period_clocks'],'flex-v3')
            self.assertEqual(len(words),20)
            for base in (1,10):
                self.assertEqual((words[base+3]&4095)+2,cycles)
                self.assertEqual((words[base+5]&4095)+3,cycles)
                self.assertEqual((words[base+8]&4095)+2,cycles)
            self.assertEqual(cycles*clock['core_period_ps'],6_400_000)

if __name__=='__main__':unittest.main()
