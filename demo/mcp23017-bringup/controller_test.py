# SPDX-License-Identifier: GPL-2.0-only
"""Native tests of the exact portable controller used by the Pico build.

The callbacks here are register-level controls, not physical I2C evidence.
Board-facing RTL integration is a separate host/controller test.
"""
import ctypes as C
import importlib.util
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
spec=importlib.util.spec_from_file_location('mcp_controller_generator',HERE/'controller_generate.py')
generator=importlib.util.module_from_spec(spec); spec.loader.exec_module(generator)

class Read(C.Structure):
    _fields_=[('reg',C.c_uint8),('phase',C.c_uint8),('bytes',C.c_uint8*2),
              ('transport_result',C.c_int),('irq_before',C.c_int),('irq_after',C.c_int),('complete',C.c_bool)]
class Result(C.Structure):
    _fields_=[('fixed',C.c_bool),('dump',C.c_bool),('event_expected',C.c_bool),('complete',C.c_bool),
              ('error',C.c_int),('delivered',C.c_uint),('read_count',C.c_uint),
              ('initial_irq',C.c_int),('after_dump_irq',C.c_int),('final_irq',C.c_int),
              ('lock_held',C.c_int*3),('lock_acquisitions',C.c_int*3),('lock_releases',C.c_int*3),
              ('dump_count',C.c_size_t),('dump_bytes',C.c_char*128),('reads',Read*8)]
ReadFn=C.CFUNCTYPE(C.c_int,C.c_void_p,C.c_uint8,C.POINTER(C.c_uint8))
IrqFn=C.CFUNCTYPE(C.c_int,C.c_void_p)
class Hal(C.Structure):
    _fields_=[('context',C.c_void_p),('read16',ReadFn),('irq_pending',IrqFn)]


class PortableControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output=Path(tempfile.mkdtemp(prefix='mcp23017-controller-test-',dir=ROOT/'build'))
        cls.source_dir=ROOT/'build/auto-regression-sources'
        cls.license=ROOT/'build/application-search-20261002/Linux-GPL-2.0.txt'
        cls.manifest=generator.generate(cls.source_dir,cls.license,cls.output/'generated')
        bridge=cls.output/'abi.c'
        bridge.write_text('#include "controller_linux.h"\nsize_t result_size(void){return sizeof(mcp_controller_result);}\n')
        cls.library=cls.output/'controller.so'
        command=['cc','-std=gnu11','-O0','-Wall','-Wextra','-Werror','-fPIC','-shared',
                 '-I',str(HERE),'-I',str(cls.output/'generated'),str(HERE/'controller_linux.c'),
                 str(bridge),'-o',str(cls.library)]
        built=subprocess.run(command,capture_output=True,text=True,timeout=30)
        (cls.output/'compile.log').write_text(built.stdout+built.stderr)
        built.check_returncode()
        cls.lib=C.CDLL(str(cls.library))
        cls.lib.mcp_controller_run.argtypes=[C.POINTER(Hal),C.c_bool,C.c_bool,C.c_bool,C.POINTER(Result)]
        cls.lib.mcp_controller_run.restype=C.c_bool
        cls.lib.result_size.restype=C.c_size_t

    def invoke(self,fixed=False,dump=True,event=True,clearing=True,fail_read=None,irq_override=None):
        state={'pending':int(event),'gpio':int(event),'calls':[]}
        @ReadFn
        def read(context,reg,data):
            state['calls'].append(reg)
            if fail_read==len(state['calls']): return -7
            value=state['pending'] if reg==14 else state['gpio']
            data[0],data[1]=value,0
            if clearing and reg in (16,18): state['pending']=0
            return 0
        @IrqFn
        def irq(context):
            return state['pending'] if irq_override is None else irq_override
        hal=Hal(None,read,irq); result=Result()
        ok=self.lib.mcp_controller_run(C.byref(hal),fixed,dump,event,C.byref(result))
        return ok,result,state

    def test_abi_and_all_sixteen_causal_controls(self):
        self.assertEqual(self.lib.result_size(),C.sizeof(Result))
        rows=[]
        for fixed,dump,event,clearing in itertools.product((False,True),repeat=4):
            ok,r,state=self.invoke(fixed,dump,event,clearing)
            self.assertTrue(ok);self.assertTrue(r.complete);self.assertEqual(r.error,0)
            expected=int(event and not (not fixed and dump and clearing))
            self.assertEqual(r.delivered,expected)
            self.assertEqual(r.final_irq,int(event and not clearing))
            self.assertEqual(r.initial_irq,int(event))
            self.assertEqual(r.after_dump_irq,int(event and not (dump and not fixed and clearing)))
            expected_regs=([14] if fixed else [14,16]) if dump else []
            expected_regs += [14,16,18]
            self.assertEqual(state['calls'],expected_regs)
            self.assertEqual(r.read_count,len(expected_regs))
            self.assertTrue(all(x.complete for x in r.reads[:r.read_count]))
            self.assertEqual(list(r.lock_held),[0,0,0])
            self.assertEqual(list(r.lock_acquisitions),list(r.lock_releases))
            rows.append(dict(fixed=fixed,dump=dump,event=event,clearing=clearing,
                             delivered=r.delivered,initial_irq=r.initial_irq,after_dump_irq=r.after_dump_irq,
                             final_irq=r.final_irq,reads=state['calls'],dump_hex=bytes(r.dump_bytes)[:r.dump_count].hex()))
        (self.output/'causal-controls.json').write_text(json.dumps(rows,indent=2)+'\n')

    def test_payload_only_comparison_misses_old_dump_effect(self):
        _,a,_=self.invoke(clearing=True);_,b,_=self.invoke(clearing=False)
        self.assertEqual(a.dump_count,b.dump_count)
        self.assertEqual(bytes(a.dump_bytes)[:a.dump_count],bytes(b.dump_bytes)[:b.dump_count])
        self.assertEqual((a.after_dump_irq,b.after_dump_irq),(0,1))
        self.assertEqual((a.delivered,b.delivered),(0,1))
        self.assertEqual(b.final_irq,1) # Mock is invalid even after notification.

    def test_failed_wire_read_cannot_be_reported_as_complete(self):
        for fail_read in range(1,6):
            ok,r,state=self.invoke(fail_read=fail_read)
            self.assertFalse(ok);self.assertFalse(r.complete);self.assertEqual(r.error,3)
            self.assertEqual(len(state['calls']),fail_read)
            self.assertFalse(r.reads[fail_read-1].complete)
            self.assertEqual(r.reads[fail_read-1].transport_result,-7)
            self.assertEqual(list(r.lock_held),[0,0,0])
            self.assertEqual(list(r.lock_acquisitions),list(r.lock_releases))

    def test_initial_irq_mismatch_aborts_before_bus_access(self):
        ok,r,state=self.invoke(event=True,irq_override=0)
        self.assertFalse(ok);self.assertEqual(r.error,2);self.assertEqual(state['calls'],[])
        ok,r,state=self.invoke(event=False,irq_override=1)
        self.assertFalse(ok);self.assertEqual(r.error,2);self.assertEqual(state['calls'],[])

    def test_unavailable_irq_is_not_fabricated(self):
        ok,r,state=self.invoke(irq_override=-1)
        self.assertFalse(ok);self.assertEqual(r.error,4);self.assertEqual(state['calls'],[])

    def test_generated_functions_match_native_preflight_bytes(self):
        from experiments.mcp23017_debugfs_source import function,FILTER_FUNCTIONS,DEBUGFS_FUNCTIONS
        text={label:(self.source_dir/info[3]).read_text() for label,info in generator.SOURCES.items()}
        for filename,label,names in [('regmap.inc','regmap',FILTER_FUNCTIONS),
                                     ('debugfs.inc','debugfs',DEBUGFS_FUNCTIONS),
                                     ('driver.inc','after_driver',['mcp_read','mcp23s08_irq'])]:
            output=(self.output/'generated'/filename).read_text()
            for name in names:self.assertIn(function(text[label],name),output)
        self.assertTrue(self.manifest['unchanged_functions'])
        self.assertFalse(self.manifest['full_kernel'])

    def test_corresponding_source_and_license_hashes_match(self):
        tree=self.output/'generated'
        self.assertEqual(generator.sha((tree/'LICENSE.GPL-2.0').read_bytes()),self.manifest['license_sha256'])
        for row in self.manifest['sources'].values():
            self.assertEqual(generator.sha((tree/row['filename']).read_bytes()),row['sha256'])
        for name,digest in self.manifest['source_sha256'].items():
            self.assertEqual(generator.sha((tree/'corresponding-source'/name).read_bytes()),digest)

    def test_modified_upstream_input_is_rejected_before_generation(self):
        cache=self.output/'modified-cache';cache.mkdir()
        for row in generator.SOURCES.values():shutil.copyfile(self.source_dir/row[3],cache/row[3])
        path=cache/generator.SOURCES['after_driver'][3];path.write_bytes(path.read_bytes()+b'\n')
        target=self.output/'must-not-exist'
        with self.assertRaisesRegex(ValueError,'Source hash mismatch'):
            generator.generate(cache,self.license,target)
        self.assertFalse(target.exists())


if __name__=='__main__':unittest.main()
