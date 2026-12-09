# SPDX-License-Identifier: Apache-2.0
"""Reject damaged public-pin evidence; set BUSCRAFT_MICROPYTHON_EVIDENCE to a run."""
import json,os,socket,subprocess,sys,tempfile,unittest
from pathlib import Path
from experiments.micropython_controller.audit import (
    DEFAULT, EXPERIMENTAL, HISTORICAL_CANDIDATE, HISTORICAL_CANDIDATE_SHA,
    HISTORICAL_RTL, audit, check_compile_log, check_rtl, clock_expected)
from experiments.micropython_controller.rtl import FINAL_RTL, TESTBENCH
from experiments.micropython_controller.run import simulate
from experiments.asic_board_loader.flex_audit import commands

class OptimizationGuardTests(unittest.TestCase):
    def test_optimized_python_rejected_before_reading_evidence(self):
        for flag in ('-O', '-OO'):
            with self.subTest(flag=flag):
                result = subprocess.run(
                    [sys.executable, flag, '-c',
                     'import experiments.micropython_controller.audit'],
                    cwd=Path(__file__).resolve().parents[1],
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('requires Python assertions', result.stderr)

@unittest.skipUnless(hasattr(os, 'fork'), 'Unix process groups')
class ControllerTimeoutTests(unittest.TestCase):
    def test_timeout_stops_simulator_descendants(self):
        child = """
import os,socket,sys,time
if not os.fork():
    listener=socket.socket(socket.AF_UNIX)
    listener.bind(sys.argv[1])
    listener.listen()
time.sleep(20)
"""
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryFile('w+') as log:
            path = str(Path(temp)/'listener.sock')
            self.assertEqual(simulate([sys.executable, '-c', child, path], os.environ, log, 1),
                             (124, True))
            self.assertTrue(Path(path).is_socket(), 'descendant never started')
            with socket.socket(socket.AF_UNIX) as connection:
                self.assertNotEqual(connection.connect_ex(path), 0, 'orphaned descendant')
            log.seek(0)
            self.assertIn('wall-time limit', log.read())


class ControllerHardwareTests(unittest.TestCase):
    def fixture(self, files, clock_name):
        clock=clock_expected(clock_name)
        sources=dict(files)
        sources[TESTBENCH]='e6e42dbd6afc33e5a40eee90bedd09380a674bb07fbb2b12273a6d357ab0cb7a'
        rtl=[*files, TESTBENCH]
        if files == HISTORICAL_RTL and clock_name == EXPERIMENTAL:
            sources[HISTORICAL_CANDIDATE]=HISTORICAL_CANDIDATE_SHA
            rtl[0]=HISTORICAL_CANDIDATE
        execution=dict(clock,compiled_rtl_sources=rtl)
        makefile=('COMPILE_ARGS += -DBOARD_HALF_PERIOD_NS='+str(clock['core_period_ps']/2000)
                  +'\nVERILOG_SOURCES = '+' '.join('/work/'+name for name in rtl))
        return execution,sources,makefile,clock

    def test_final_compiles_same_core_at_either_frequency(self):
        for profile in (DEFAULT,EXPERIMENTAL):
            args=self.fixture(FINAL_RTL,profile)
            self.assertEqual(check_rtl(*args),('final-8x4-build-4',FINAL_RTL,'src/flex_core.v'))

    def test_old_40mhz_uses_only_the_hashed_candidate(self):
        args=self.fixture(HISTORICAL_RTL,EXPERIMENTAL)
        self.assertEqual(check_rtl(*args)[2],HISTORICAL_CANDIDATE)
        args[1][HISTORICAL_CANDIDATE]='0'*64
        with self.assertRaises(AssertionError):check_rtl(*args)

    def test_final_refuses_substitution_even_when_makefile_matches_receipt(self):
        execution,sources,makefile,clock=self.fixture(FINAL_RTL,EXPERIMENTAL)
        sources[HISTORICAL_CANDIDATE]=HISTORICAL_CANDIDATE_SHA
        execution['compiled_rtl_sources'][0]=HISTORICAL_CANDIDATE
        makefile=makefile.replace('src/flex_core.v',HISTORICAL_CANDIDATE)
        with self.assertRaises(AssertionError):check_rtl(execution,sources,makefile,clock)

    def test_mixed_revisions_and_mislabeled_period_rejected(self):
        execution,sources,makefile,clock=self.fixture(FINAL_RTL,EXPERIMENTAL)
        with self.assertRaises(AssertionError):
            check_rtl(execution,sources,makefile.replace('12.5','12.55'),clock)
        sources['src/flex_loader.v']=HISTORICAL_RTL['src/flex_loader.v']
        with self.assertRaises(AssertionError):check_rtl(execution,sources,makefile,clock)

    def test_compile_log_must_match_makefile_and_recorded_clock(self):
        execution,sources,makefile,clock=self.fixture(FINAL_RTL,EXPERIMENTAL)
        line='/opt/bin/iverilog -o sim.vvp -s tb -DBOARD_HALF_PERIOD_NS=12.5 '
        line+=makefile.split('VERILOG_SOURCES = ')[1]
        check_compile_log(line,makefile,clock)
        for damaged in (line.replace('/work/src/flex_core.v','/tmp/src/flex_core.v'),
                        line.replace('12.5','25.0'), line+'\n'+line):
            with self.assertRaises(AssertionError):check_compile_log(damaged,makefile,clock)
        with self.assertRaises(AssertionError):
            check_rtl(execution,sources,makefile.replace('/work/src/flex_core','/tmp/src/flex_core'),clock)

    def test_final_cannot_use_legacy_implicit_clock(self):
        execution,sources,makefile,clock=self.fixture(FINAL_RTL,DEFAULT)
        del execution['clock_profile']
        with self.assertRaises(AssertionError):check_rtl(execution,sources,makefile,clock)

    def test_read_selectors_follow_the_compiled_loader(self):
        for selector in range(16):
            before={'rst_n':1,'ui_in':0}
            after=dict(before,ui_in=selector<<4|7)
            for limit in (5,10):
                if selector <= limit:
                    self.assertEqual(commands([before,after],False,max_read_selector=limit),[])
                else:
                    with self.assertRaises(AssertionError):
                        commands([before,after],False,max_read_selector=limit)


@unittest.skipUnless(os.environ.get('BUSCRAFT_MICROPYTHON_EVIDENCE'), 'requires recorded controller qualification')
class EvidenceMutationTests(unittest.TestCase):
    def check(self, folder):
        binary = os.environ.get('BUSCRAFT_MICROPYTHON_BINARY')
        return audit(folder, micropython_binary=Path(binary) if binary else None)
    def fixture(self, name, mutate):
        source=Path(os.environ['BUSCRAFT_MICROPYTHON_EVIDENCE']).resolve()
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);target=Path(temp.name)
        for child in source.iterdir():
            if child.name!=name:(target/child.name).symlink_to(child,target_is_directory=child.is_dir())
        values=json.loads((source/name).read_text());mutate(values)
        (target/name).write_text(json.dumps(values))
        return target
    def test_recorded_pass(self):
        self.assertTrue(self.check(Path(os.environ['BUSCRAFT_MICROPYTHON_EVIDENCE']))['passed'])
    def test_larger_actual_heap_rejected(self):
        def damage(execution):
            execution['client_command'][2]='heapsize=512K'
        with self.assertRaises(AssertionError):self.check(self.fixture('execution.json',damage))
    def test_duplicate_case_rejected(self):
        def damage(result):
            result['report']['cases'].append(result['report']['cases'][0])
        with self.assertRaises(AssertionError):self.check(self.fixture('result.json',damage))
    def test_changed_sensor_bit_rejected(self):
        def damage(rows):
            next(r for r in rows if r.get('kind')=='max31855')['bits'][0]['bit']^=1
        with self.assertRaises(AssertionError):self.check(self.fixture('bus.json',damage))
    def test_stopped_uart_rejected(self):
        def damage(rows):
            for r in rows:r['uio_out']|=2
        with self.assertRaises(AssertionError):self.check(self.fixture('outputs.json',damage))
    def test_uart_output_disable_rejected(self):
        def damage(rows):
            for r in rows:r['uio_oe']&=~2
        with self.assertRaises(AssertionError):self.check(self.fixture('outputs.json',damage))
    def test_fabricated_checkpoint_rejected(self):
        def damage(result):
            case=next(r for r in result['report']['cases'] if r['name']=='continuous_ack_timeout')
            case['after']['edges']+=1
        with self.assertRaises(AssertionError):self.check(self.fixture('result.json',damage))
    def test_clock_gap_rejected(self):
        def damage(rows):
            for a,b in zip(rows,rows[1:]):
                if a['pwm']==b['pwm']==1:
                    b['edges']+=10;return
            raise AssertionError('no continuous interval')
        with self.assertRaises(AssertionError):self.check(self.fixture('pins.json',damage))
if __name__=='__main__':unittest.main()
