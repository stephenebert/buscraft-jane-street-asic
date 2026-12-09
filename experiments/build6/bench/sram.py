# SPDX-License-Identifier: Apache-2.0
"""Expose each SRAM output as a scalar for Icarus' SDF IOPATH grammar."""
import re


ports = [f'A_DOUT_{i}' for i in range(16)]

def scalar_model(source):
    assert source.count('    A_DOUT,') == 1
    assert source.count('    output [15:0] A_DOUT;') == 1
    vector_path = '(posedge A_CLK *> (A_DOUT : A_DIN)) = (1.0, 1.0);'
    assert source.count(vector_path) == 1
    return source.replace('    A_DOUT,','    '+', '.join(ports)+',').replace(
        '    output [15:0] A_DOUT;', '    output '+', '.join(ports)+';\n    wire [15:0] A_DOUT;\n'+
        '\n'.join(f'    assign {p} = A_DOUT[{i}];' for i,p in enumerate(ports))).replace(vector_path,
        '\n'.join(f'(posedge A_CLK => ({p} : A_DIN[{i}])) = (1.0, 1.0);' for i,p in enumerate(ports))).replace('(posedge A_BIST_CLK *> (A_DOUT : A_BIST_DIN)) = (1.0, 1.0);',
        '\n'.join(f'(posedge A_BIST_CLK => ({p} : A_BIST_DIN[{i}])) = (1.0, 1.0);' for i,p in enumerate(ports)))

def sdf_outputs(source):
    return re.sub(r'A_DOUT\[(\d+)\]', lambda m:ports[int(m[1])],source)

def scalar_netlist(source):
    pat=r'\.A_DOUT\(\{([^{}]+)\}\)'
    def expand(m):
        bits=m[1].split(',')
        assert len(bits) == 16
        return ',\n    '.join(f'.{p}({bit.strip()} )' for p,bit in zip(reversed(ports),bits))
    src,count=re.subn(pat,expand,source)
    assert count==5
    return src

def propagation_only_macro_checks(source):
    """Icarus cannot parse the condition-bearing bus-bit timing checks. Keep all propagation arcs."""
    parts=source.split('\n (CELL\n')
    counts=[]
    for i,cell in enumerate(parts):
        if not cell.startswith('  (CELLTYPE "RM_IHPSG13_1P_512x16_c2_bm_bist")'):
            continue
        start=cell.index('  (TIMINGCHECK')
        pos=cell.index('(',start)
        level=0
        for end in range(pos,len(cell)):
            level += (cell[end]=='(') - (cell[end]==')')
            if level==0:
                break
        omitted=cell[pos:end+1]
        assert 'IOPATH' not in omitted and 'INTERCONNECT' not in omitted
        counts.append(sum(omitted.count('('+k+' ') for k in ['HOLD','SETUP','SETUPHOLD','WIDTH','RECREM','RECOVERY','REMOVAL','PERIOD']))
        parts[i]=cell[:start]+cell[end+1:]
    assert len(counts) in (1,5) and min(counts)>0
    return '\n (CELL\n'.join(parts), counts
