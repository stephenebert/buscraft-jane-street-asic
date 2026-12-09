"""Replay the complete host session through the public pins in a single batch."""
from pathlib import Path
import argparse,hashlib,json,subprocess
from experiments.build7.words import ROOT, image
from tools.hardware_profile import WIDE
from tools.sram_simulation import bind_fixture, sram_models

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def run():
    if not __debug__: raise RuntimeError('Assertions must be enabled')
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('reference',type=Path)
    parser.add_argument('--netlist',type=Path)
    parser.add_argument('--cells',type=Path)
    args=parser.parse_args()
    out=args.out
    ref=args.reference
    out.mkdir(parents=True)
    bench, sources=bind_fixture(ROOT,ROOT/'test/sensor_service_bridge.v',out,WIDE)
    if args.netlist:
        sources=sram_models(ROOT)+[args.cells/'sg13cmos5l_udp.v',args.cells/'sg13cmos5l_stdcell.v',args.netlist]
    binary=out/'word.vvp'
    subprocess.run(['iverilog','-g2012','-DFUNCTIONAL','-DSIM','-s','sensor_service_bridge',
                    '-Psensor_service_bridge.PERIOD=20','-o',binary,*sources,bench],check=True)
    with (ref/'transport.jsonl').open() as src, (out/'requests').open('w') as tx, (out/'expected').open('w') as rx:
        print('READY',file=rx)
        for line in src:
            op,v,response=json.loads(line)
            print(op,v,file=tx)
            print(response,file=rx)
    with (out/'requests').open() as tx, (out/'observed').open('w') as rx:
        subprocess.run(['vvp',binary,'+TRACE='+str(out/'pins.csv')],stdin=tx,stdout=rx,check=True)
    # Some Icarus releases append $finish information after the response.
    expected=(out/'expected').read_text().splitlines()
    observed=(out/'observed').read_text().splitlines()
    assert len(expected)>2 and expected[-1]=='BYE'
    assert expected==observed[:len(expected)]
    assert all('$finish called' in line for line in observed[len(expected):])
    assert sha(out/'pins.csv')==sha(ref/'pins.csv')
    reference=json.loads((ref/'summary.json').read_text())
    assert len(reference['engines'])==4
    for case in reference['engines']:
        program,words=image(case['index'])
        assert case['results']==words and len(words)==68 and case['length']==len(program.words)==507
    result=dict(netlist_sha256=sha(args.netlist) if args.netlist else None,clock_ns=20,
                mode='complete pin and host reply replay',requests=len(expected)-1,
                engines=reference['engines'],pins_sha256=sha(out/'pins.csv'),responses_sha256=sha(out/'expected'),
                reference_transport_sha256=sha(ref/'transport.jsonl'))
    (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS',len(expected)-1,'responses and every public pin sample')
if __name__=='__main__':run()
