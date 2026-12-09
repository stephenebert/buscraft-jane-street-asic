#!/usr/bin/env python3
"""Independent retained RTL/final-gate public observation comparison, no DUT model."""
import argparse,hashlib,itertools,json,re
from pathlib import Path
PORTS=('clk','ena','rst_n','ui_in','uio_in','uo_out','uio_out','uio_oe')
WIDTHS={'clk':1,'ena':1,'rst_n':1,'ui_in':8,'uio_in':8,'uo_out':8,'uio_out':8,'uio_oe':8}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def need(ok,message):
    if not ok:raise ValueError(message)
def save(path,value):Path(path).write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')


def public_states(path):
    """Yield top-level values after every VCD timestamp's delta changes settle."""
    with Path(path).open() as stream:
        scope=[];codes={};header=[]
        for line in stream:
            header.append(line)
            if line.startswith('$scope'):scope.append(line.split()[2])
            elif line.startswith('$upscope'):scope.pop()
            elif line.startswith('$var') and scope==['tb']:
                parts=line.split();width,code,name=int(parts[2]),parts[3],parts[4]
                if name in PORTS:
                    need(width==WIDTHS[name],'public VCD width differs');codes[code]=name
            elif line.startswith('$enddefinitions'):break
        need(set(codes.values())==set(PORTS),'public VCD port inventory differs')
        need(re.search(r'\$timescale\s+1ps\s+\$end',''.join(header)) is not None,'VCD precision differs')
        current={};when=0;previous=None
        for line in stream:
            line=line.strip()
            if not line or line.startswith('$'):continue
            if line.startswith('#'):
                if len(current)==len(PORTS):
                    state=tuple(current[n] for n in PORTS)
                    if state!=previous:yield when,state;previous=state
                when=int(line[1:]);continue
            if line[0].lower()=='b':value,code=line[1:].split()
            elif line[0].lower() in '01xz':value,code=line[0],line[1:]
            else:continue
            if code in codes:
                name=codes[code];value=value.lower();pad=value[0] if value[0] in 'xz' else '0'
                current[name]=value.rjust(WIDTHS[name],pad)
        if len(current)==len(PORTS):
            state=tuple(current[n] for n in PORTS)
            if state!=previous:yield when,state


def compare_vcd(left,right):
    count=0;last=0;digest=hashlib.sha256()
    for a,b in itertools.zip_longest(public_states(left),public_states(right)):
        need(a==b,'settled public VCD mismatch at group %d: %r versus %r'%(count,a,b))
        count+=1;last=a[0];digest.update((str(a[0])+':'+','.join(a[1])+'\n').encode())
    need(count>100,'unexpectedly short public trace')
    return dict(matched_groups=count,last_change_ps=last,normalized_sha256=digest.hexdigest(),
                rtl_vcd_sha256=sha(left),gate_vcd_sha256=sha(right))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rtl',required=True,type=Path);p.add_argument('--gates',required=True,type=Path)
    p.add_argument('--controls',required=True,type=Path);p.add_argument('--identity-rtl',required=True,type=Path)
    p.add_argument('--sequence-rtl',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    for name in ('rtl','gates','controls','identity_rtl','sequence_rtl'):setattr(a,name,getattr(a,name).resolve())
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    report=dict(schema='identity-rtl-gate-comparison-v1',status='running',comparisons={},limits=[
        'Functional final-netlist replay without SDF; timestamp comparison uses settled delta-cycle values.',
        'Default/boundary public traces and identity UART compare exactly; sequence gate coverage is representative16frames, not full89-runmatrix.'])
    try:
        rtl,gate,controls=read(a.rtl/'result.json'),read(a.gates/'result.json'),read(a.controls/'result.json')
        need(rtl['status']==gate['status']==controls['status']=='passed' and rtl['passed']==gate['passed']==11,'required execution incomplete')
        need(gate['netlist_sha256']==controls['netlist_sha256'],'gate netlist identity differs')
        need(sha(Path(gate['netlist']))==gate['netlist_sha256'],'final exported netlist changed')
        report['netlist_sha256']=gate['netlist_sha256']
        report['candidate_rtl_sha256']={n:h for n,h in rtl['source_hashes'].items() if n.startswith('src/')}
        report['unchanged_test_sha256']={n:h for n,h in rtl['source_hashes'].items() if n.startswith('test/')}
        for name,digest in rtl['source_hashes'].items():
            if name.startswith(('src/','test/')):need(gate['source_hashes'][name]==digest,'RTL/gate source or acceptance changed: '+name)
        for suite in ('default','boundary'):
            report['comparisons'][suite]=compare_vcd(a.rtl/suite/'tb.vcd',a.gates/suite/'tb.vcd')
        identity=read(a.identity_rtl/'result.json')
        for name,digest in rtl['source_hashes'].items():
            if name.startswith('src/'):
                need(controls['source_hashes'][name]==identity['source_sha256'][name]==digest,'identity/gate RTL binding differs')
        need(controls['source_hashes']['experiments/identity_readback/testbench.v']==identity['source_sha256']['experiments/identity_readback/testbench.v'],'identity fixture changed')
        need(identity['functional']=={k:controls['identity'][k] for k in identity['functional']},'identity result inventory differs')
        identity_manifest=a.identity_rtl/'manifest.json'
        if identity_manifest.is_file():
            manifest=read(identity_manifest)['files_sha256']
            need(sha(a.identity_rtl/'result.json')==manifest['result.json'],'retained identity report binding differs')
            rtl_uart_path=a.identity_rtl/'uart-bits.txt'
            need(sha(rtl_uart_path)==manifest['uart-bits.txt'],'retained identity UART binding differs')
        else:rtl_uart_path=a.identity_rtl/'positive/uart-bits.txt'
        rtl_uart=rtl_uart_path.read_bytes();gate_uart=(a.controls/'identity-positive/uart-bits.txt').read_bytes()
        need(rtl_uart==gate_uart,'identity peer UART differs from RTL capture')
        need(controls['identity_corruption_detected'],'gate corruption control missing')
        report['comparisons']['identity']=dict(**identity['functional'],exact_uart_bits=True,uart_trace_sha256=hashlib.sha256(gate_uart).hexdigest(),rtl_uart_path=str(rtl_uart_path),
            retained_manifest_sha256=sha(identity_manifest) if identity_manifest.is_file() else None)
        sequence=read(a.sequence_rtl/'result.json');need(sequence['status']=='passed','candidate40 RTL sequence incomplete')
        for name,digest in rtl['source_hashes'].items():
            if name.startswith('src/'):need(sequence['source_hashes'][name]==digest,'sequence/candidate RTL binding differs')
        need(sequence['source_hashes']['experiments/reply_sequence/testbench.v']==controls['source_hashes']['experiments/reply_sequence/testbench.v'],'reply fixture changed')
        gate_replies={v['policy']:v for v in controls['reply_runs']}
        full=next(v for v in sequence['simulations'] if v['name']=='e0-p1-cycle-transport')
        cycle=[t['observed_word'] for t in full['audit']['metrics']['transactions'] if t['bits']==32][:8]
        need(cycle==gate_replies['cycle']['observed_words'],'cyclic gate words differ from first8completed RTL reads')
        hold=next(v for v in sequence['simulations'] if v['name']=='e0-p1-hold_last-exhaustion')
        hold_words=[t['observed_word'] for t in hold['audit']['metrics']['transactions']]
        need(hold_words==gate_replies['hold_last']['observed_words'],'hold-last gate words differ')
        need((a.sequence_rtl/'e0-p1-hold_last-exhaustion/trace.csv').read_bytes()==(a.controls/'hold_last-busy/trace.csv').read_bytes(),'identical-stimulus hold-last public trace differs')
        report['comparisons']['sequence']=dict(cycle_words=cycle,hold_last_words=hold_words,hold_last_exact_public_trace=True,hold_last_trace_sha256=sha(a.controls/'hold_last-busy/trace.csv'),
                   cycle_comparison='Same first8completed replies; RTL transport suite also contains intervening aborts, so not an exact whole-trace comparison.')
        # The parser must reject a changed public output in a real captured trace.
        source=a.gates/'default/tb.vcd';wrong=out/'wrong-public-output.vcd'
        text=source.read_text();port=re.search(r'\$var wire 8 (\S+) uo_out ',text)
        need(port is not None,'negative control port unavailable')
        marker='b0 '+port.group(1);need(marker in text,'negative control anchor unavailable')
        wrong.write_text(text.replace(marker,'b1 '+port.group(1),1));rejected=False
        try:compare_vcd(a.rtl/'default/tb.vcd',wrong)
        except ValueError:rejected=True
        need(rejected,'changed public output control was accepted')
        report['negative_control']=dict(rejected=True,description='One public uo_out vector in a copied gateVCD changed0→1',
                                       altered_trace_sha256=sha(wrong),source_trace_sha256=sha(source))
        report['inputs']={str(path):sha(path) for path in [a.rtl/'result.json',a.gates/'result.json',a.controls/'result.json',a.identity_rtl/'result.json',a.sequence_rtl/'result.json']}
        report['verifier_sha256']=sha(Path(__file__));report['status']='passed'
    except Exception as error:report.update(status='failed',error=repr(error));raise
    finally:save(out/'result.json',report)
    print(json.dumps(dict(status=report['status'],comparisons=list(report['comparisons']))))

if __name__=='__main__':main()
