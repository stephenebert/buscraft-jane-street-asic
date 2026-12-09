#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain the binary-router counterexample and check the repaired output cone.

Extracts the actual combinational output block without editing its statements.
Icarus demonstrates one possible binary-select propagation order; Yosys proves
combinational independence given stable one-hot ownership of the observed pin.
A synthesized cone check excludes binary descriptors and unrelated ownership
columns. No analog glitch, metastability, SDF, or physical-timing proof follows.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_SHA = '9f0a64f765d6ad3ed0df6826dc087067c93e4c8b97a31e5661cf3f2428273254'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def quote(path):
    return '"' + str(path).replace('\\', '\\\\').replace('"', '\\"') + '"'


def cone(source, name):
    start = '    integer physical_pin, logical_pin;'
    end = '    genvar logical_input;'
    if source.count(start) != 1 or source.count(end) != 1:
        raise AssertionError('output-cone extraction boundaries are not unique')
    block = source[source.index(start):source.index(end)]
    return '''module %s(input [31:0] route_active, input [63:0] route_owners,
input [7:0] pins, directions, output reg [7:0] routed_pins, routed_directions);
%s
endmodule
''' % (name, block)


def run(command, log):
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    log.write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError('command failed: ' + str(log))
    return result.stdout + result.stderr


def cone_dependencies(netlist):
    mod = netlist['modules']['current_router']
    drivers = {}
    for cell in mod['cells'].values():
        ins = {bit for port, bits in cell['connections'].items()
               if cell['port_directions'][port] == 'input' for bit in bits
               if type(bit) is int}
        for port, bits in cell['connections'].items():
            if cell['port_directions'][port] == 'output':
                for bit in bits:
                    if type(bit) is int:
                        drivers.setdefault(bit, set()).update(ins)
    ports = mod['ports']
    inputs = {bit: (name, i) for name, port in ports.items()
              if port['direction'] == 'input' for i, bit in enumerate(port['bits'])}

    def leaves(bit, seen=None):
        if type(bit) is not int:
            return set()
        if bit in inputs:
            return {inputs[bit]}
        seen = set() if seen is None else seen
        if bit in seen:
            return set()
        seen.add(bit)
        result = set()
        for parent in drivers.get(bit, ()):
            result.update(leaves(parent, seen))
        return result

    records = []
    for output, data_port in [('routed_pins', 'pins'), ('routed_directions', 'directions')]:
        for physical, bit in enumerate(ports[output]['bits']):
            actual = leaves(bit)
            expected = {(data_port, logical) for logical in range(8)}
            expected |= {('route_owners', logical * 8 + physical) for logical in range(8)}
            if actual != expected:
                raise AssertionError('unexpected cone dependencies for %s[%d]: %r' %
                                     (output, physical, sorted(actual)))
            records.append({'output': '%s[%d]' % (output, physical),
                            'input_leaves': ['%s[%d]' % leaf for leaf in sorted(actual)]})
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--original-top', type=Path,
                        default=ROOT / 'experiments/pin_routing/controls/binary_priority_top.v',
                        help='retained pre-fix full top RTL; defaults to tracked negative control')
    parser.add_argument('--tools', type=Path, required=True,
                        help='installed OSS CAD Suite root or bin directory')
    args = parser.parse_args()
    tools = args.tools.resolve()
    if not (tools / 'yosys').is_file():
        tools = tools / 'bin'
    output = args.output.resolve()
    if output.exists():
        parser.error('output exists; choose a fresh path')
    output.mkdir(parents=True)
    report = {'schema': 'pin-routing-output-cone-check-v1', 'status': 'running',
              'limits': ['Extracted output logic only; loader/core behavior tested separately.',
                         'SAT assumes observed ownership column remains one-hot and stable.',
                         'Counterexample is an explanatory bit-propagation model, not SDF.',
                         'No analog glitch, metastability, electrical or full timing proof.']}
    try:
        if sha(args.original_top) != ORIGINAL_SHA:
            raise AssertionError('unexpected original router hash')
        originals = {
            'original_top.v': args.original_top.resolve(),
            'current_top.v': ROOT / 'experiments/pin_routing/rtl/flex_top.v',
            'current_loader.v': ROOT / 'experiments/pin_routing/rtl/flex_loader.v',
            'plan.md': ROOT / 'experiments/pin_routing/plan.md',
            'control-README.md': ROOT / 'experiments/pin_routing/controls/README.md',
            'hazard_tb.v': ROOT / 'experiments/pin_routing/hazard_tb.v',
            'route_hazard_check.py': Path(__file__).resolve(),
        }
        report['source_hashes'] = {str(path): sha(path) for path in originals.values()}
        source = output / 'source'; source.mkdir()
        for name, path in originals.items():
            shutil.copyfile(path, source / name)
        report['tool_hashes'] = {}
        for name in ('yosys', 'iverilog', 'vvp'):
            path = tools / name
            report['tool_hashes'][str(path)] = sha(path)
            native = tools.parent / 'libexec' / name
            if native.is_file():
                report['tool_hashes'][str(native)] = sha(native)
        report['tool_hashes'][str(Path(sys.executable).resolve())] = sha(Path(sys.executable).resolve())
        for name in ('yosys', 'iverilog', 'vvp'):
            run([str(tools / name), '-V'], output / (name + '-version.log'))
        original = cone((source / 'original_top.v').read_text(), 'original_router')
        current = cone((source / 'current_top.v').read_text(), 'current_router')
        (output / 'original_cone.v').write_text(original)
        (output / 'current_cone.v').write_text(current)
        cmd = [str(tools / 'iverilog'), '-g2012', '-s', 'route_hazard_tb', '-o',
               str(output / 'counterexample.vvp'), str(output / 'original_cone.v'),
               str(output / 'current_cone.v'), str(source / 'hazard_tb.v')]
        report['compile_command'] = cmd
        run(cmd, output / 'compile.log')
        log = run([str(tools / 'vvp'), str(output / 'counterexample.vvp')], output / 'counterexample.log')
        if 'PASS original_counterexample_and_registered_owner_transition' not in log:
            raise AssertionError('missing bit-skew demonstration result')
        report['old_counterexample_observed'] = True

        # All unrelated ownership/data/direction bits and binary descriptors are
        # unconstrained. The live physical column is fixed to one owner whose
        # direction is enabled. Repeat for each of the eight logical owners.
        prop = '''module router_property #(parameter LIVE_INDEX=0)(
 input [2:0] physical, input [63:0] arbitrary_owners,
 input [31:0] arbitrary_routes, input [7:0] data, arbitrary_directions,
 output good);
 reg [63:0] owners;
 reg [7:0] directions;
 wire [7:0] po,oe;
 integer l;
 always @* begin
  owners=arbitrary_owners;
  for(l=0;l<8;l=l+1) owners[l*8+physical]=(l==LIVE_INDEX);
  directions=arbitrary_directions;directions[LIVE_INDEX]=1'b1;
 end
 current_router dut(arbitrary_routes,owners,data,directions,po,oe);
 assign good=oe[physical] && (po[physical]==data[LIVE_INDEX]);
endmodule
'''
        (output / 'property.v').write_text(prop)
        report['sat_proofs'] = []
        for logical in range(8):
            script = output / ('prove-%d.ys' % logical)
            script.write_text('read_verilog -sv %s %s\nchparam -set LIVE_INDEX %d router_property\n'
                              'prep -top router_property -flatten\n'
                              'sat -verify -prove good 1 -show-inputs -show-outputs\n' %
                              (quote(output / 'current_cone.v'), quote(output / 'property.v'), logical))
            satlog = run([str(tools / 'yosys'), '-Q', '-T', '-s', str(script)],
                         output / ('prove-%d.log' % logical))
            if 'SAT proof finished - no model found: SUCCESS!' not in satlog:
                raise AssertionError('missing SAT proof success')
            report['sat_proofs'].append({'logical_owner': logical,
                                         'all_physical_pins': True, 'status': 'pass'})
        script = output / 'connectivity.ys'
        script.write_text('read_verilog -sv %s\nprep -top current_router\nwrite_json %s\n' %
                          (quote(output / 'current_cone.v'), quote(output / 'connectivity.json')))
        run([str(tools / 'yosys'), '-Q', '-T', '-s', str(script)], output / 'connectivity.log')
        report['output_cones'] = cone_dependencies(json.loads((output / 'connectivity.json').read_text()))
        for name, path in originals.items():
            expected = report['source_hashes'][str(path)]
            if sha(path) != expected or sha(source / name) != expected:
                raise AssertionError('source changed during check')
        for path, expected in report['tool_hashes'].items():
            if sha(path) != expected:
                raise AssertionError('tool changed during check')
        report.update(status='pass', binary_route_bits_in_output_cone=False,
                      unrelated_ownership_columns_in_output_cone=False,
                      inputs_unchanged=True)
        code = 0
    except Exception as error:
        report.update(status='fail', failure=str(error)); code = 1
    report['artifacts'] = {str(path.relative_to(output)): sha(path)
                           for path in sorted(output.rglob('*')) if path.is_file()}
    save(output / 'report.json', report)
    print('%s %s' % (report['status'].upper(), output / 'report.json'))
    return code


if __name__ == '__main__':
    sys.exit(main())
