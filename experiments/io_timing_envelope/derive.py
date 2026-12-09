#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Inspect the retained endpoint cells and their timing-table axes before STA."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def groups(text, kind):
    pattern = re.compile(r'\b'+re.escape(kind)+r'\s*\(\s*([^)]*)\)\s*\{')
    for m in pattern.finditer(text):
        depth, i = 1, m.end()
        while depth:
            if text[i] == '{': depth += 1
            elif text[i] == '}': depth -= 1
            i += 1
        yield m.group(1).strip().strip('"'), text[m.end():i-1]


def axes(body):
    out = []
    for kind in ('cell_rise', 'cell_fall', 'rise_transition', 'fall_transition', 'rise_constraint', 'fall_constraint'):
        for template, table in groups(body, kind):
            indices = {}
            for axis in (1,2):
                m = re.search(r'index_'+str(axis)+r'\s*\(\s*"([^"]+)"\s*\)', table)
                if m:
                    values = [float(s) for s in m.group(1).split(',')]
                    indices[str(axis)] = {'minimum': min(values), 'maximum': max(values)}
            out.append({'kind':kind,'template':template,'axes':indices})
    return out


def derive(ref):
    net = ref/'input/design.nl.v'
    text = net.read_text()
    inputs = ['ena','rst_n']+[f'{p}[{i}]' for p in ('ui_in','uio_in') for i in range(8)]
    outputs = [f'{p}[{i}]' for p in ('uio_oe','uio_out','uo_out') for i in range(8)]
    cells = [(cell, inst, dict(re.findall(r'\.(\w+)\(([^)]*)\)',body))) for cell,inst,body in re.findall(r'\n\s*(sg13cmos5l_\w+)\s+(\S+)\s*\((.*?)\);', text, re.S)]
    # Netlist here is flat and each port is directly bound to a cell pin.
    endpoint = {'inputs': {}, 'outputs': {}}
    for category, ports in [('inputs',inputs),('outputs',outputs)]:
        for port in ports:
            endpoint[category][port] = [{'cell':c,'instance':i,'pin':p} for c,i,b in cells for p,n in b.items() if n.strip()==port]
    if not all(endpoint['outputs'].values()): raise ValueError('An output has no endpoint')
    libraries = {}
    for lib in sorted((ref/'input/pdk/libs.ref/sg13cmos5l_stdcell/lib').glob('*.lib')):
        libtext=lib.read_text()
        timeunit=re.search(r'time_unit\s*:\s*"([^"]+)"',libtext)[1]
        capunit=re.search(r'capacitive_load_unit\s*\(\s*([\d.]+)\s*,\s*(\w+)\s*\)',libtext).groups()
        if timeunit!='1ns' or capunit!=('1','pf'):
            raise ValueError('Unsupported library units')
        templates={}
        for name,body in groups(libtext,'lu_table_template'):
            templates[name]={k:v for k,v in re.findall(r'(variable_[12])\s*:\s*(\w+)',body)}
        bycell = dict(groups(libtext,'cell'))
        needed = {e['cell'] for group in endpoint.values() for es in group.values() for e in es}
        facts={}
        for cell in sorted(needed):
            pins = {}
            for pin, body in groups(bycell[cell],'pin'):
                direction = re.search(r'direction\s*:\s*"?(\w+)',body)[1]
                caps = re.findall(r'^\s*(max_capacitance|max_transition|capacitance)\s*:\s*([\d.eE+-]+)',body,re.M)
                tables = axes(body)
                for t in tables: t['variables']=templates.get(t['template'],{})
                pins[pin]={'direction':direction,'limits':{k:float(v) for k,v in caps},'tables':tables}
            facts[cell]=pins
        for port, endpoints in endpoint['inputs'].items():
            if not endpoints or any(facts[e['cell']][e['pin']]['direction'] != 'input' for e in endpoints):
                raise ValueError('Input receiver missing or direction mismatch: '+port)
        for port, endpoints in endpoint['outputs'].items():
            if len(endpoints) != 1 or facts[endpoints[0]['cell']][endpoints[0]['pin']]['direction'] != 'output':
                raise ValueError('Expected exactly one output driver: '+port)
        for cell, pins in facts.items():
            for pin, detail in pins.items():
                for table in detail['tables']:
                    if set(table['axes']) != {'1','2'} or set(table['variables']) != {'variable_1','variable_2'}:
                        raise ValueError('Missing local table axis/template: '+cell+'/'+pin)
        libraries[lib.name]={'units':{'time':'1ns','capacitance':'1pF','slew_threshold_percent':[20,80]},'sha256':sha(lib),'cells':facts,'defaults':{k:float(v) for k,v in re.findall(r'(default_max_capacitance|default_max_transition)\s*:\s*([\d.eE+-]+)',libtext)}}
    return {'schema':'io-endpoint-library-bounds-v1','netlist_sha256':sha(net),'endpoints':endpoint,'libraries':libraries,'scope':'Cell-table inputs and block ports only; package/pad/PCB not modeled'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('reference',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    a.output.write_text(json.dumps(derive(a.reference),indent=2,sort_keys=True)+'\n')
if __name__=='__main__':main()
