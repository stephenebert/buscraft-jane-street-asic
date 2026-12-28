import sys, os, subprocess, hashlib, json
from pathlib import Path
import target
here=Path(__file__).resolve().parent
repo=here.parent/'buscraft-jane-street-asic'
sys.path.insert(0,str(repo/'experiments/four-readers'))
import run as orig
base=orig.base
assert __debug__
def compile_model(work,name,files,flags):
    bench=here/'bench.sv'
    if name=='timed':
        (work/'guarded.sv').write_text(orig.wire_delay.instrument(bench.read_text()))
        bench=work/'guarded.sv'
    with (work/(name+'.log')).open('w') as out:
        subprocess.run(['iverilog','-g2012',*flags,'-s','pins_tb','-I',base.LOADER.parent,'-I',repo/'src','-o',work/(name+'.vvp'),*files,bench],stdout=out,stderr=subprocess.STDOUT,check=True)
    print('built',name,flush=True)
if __name__=='__main__':
    for line in (repo/'experiments/build7/qualification-inputs.sha256').read_text().splitlines():
        sha,name=line.split(None,1)
        assert base.digest((repo/name).read_bytes())==sha,name
    program=target.program()
    assert len(program)<=512 and not any(0x4c00<=w<=0x4fff for w in program)
    (here/'target.hex').write_text(''.join('%04x\n'%w for w in program))
    print(len(program),'words',flush=True)
    orig.compile_model=compile_model
    views=orig.build(here/'sim',here.parent/'protocol-emulator-submission/build/build7-private-20261207/cleanup/roundtrip/Buscraft-physical.zip')
    print('Checked physical kit and timing files:', list(views))
    print('Timing calibration:',orig.wire_delay.calibrate())
