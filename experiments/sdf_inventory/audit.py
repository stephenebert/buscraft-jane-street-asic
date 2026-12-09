# SPDX-License-Identifier: Apache-2.0
"""Inventory retained OpenSTA SDF syntax and its flat-netlist correspondence.

This parser does not execute a simulator or establish timing annotation coverage.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

TOP = 'tt_um_stephen_ebert_flex'
CORNERS = {'nom_fast_1p32V_m40C': (1.32, -40.0),
           'nom_slow_1p08V_125C': (1.08, 125.0),
           'nom_typ_1p20V_25C': (1.20, 25.0)}
OMITTED_TYPES = {'sg13cmos5l_decap_8', 'sg13cmos5l_decap_4',
                 'sg13cmos5l_fill_1', 'sg13cmos5l_fill_2',
                 'sg13cmos5l_tiehi', 'sg13cmos5l_antennanp'}
TOKEN = re.compile(r'\s+|//[^\n]*|/\*.*?\*/|"(?:[^"\\]|\\.)*"|[()]|[^()\s"]+', re.S)
IDENT = r'(?:\\[^\s]+|[A-Za-z_$][\w$]*)'
# These are the retained export's inventory, not a general SDF specification.
# Pin/connectivity checks alone cannot detect a removed delay or timing check.
EXPECTED_ENTRIES = {'ABSOLUTE': 30201, 'CELL': 30201, 'COND': 30992,
                    'DELAY': 30201, 'HOLD': 9498, 'INTERCONNECT': 67028,
                    'IOPATH': 93207, 'RECOVERY': 4749, 'REMOVAL': 4749,
                    'SETUP': 9498, 'TIMINGCHECK': 4749, 'WIDTH': 14247,
                    'empty_IOPATH_delay_values': 4749}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def children(text):
    """Yield parsed direct DELAYFILE children, retaining nested structure."""
    stack, started, ended, pos = [], False, False, 0
    for match in TOKEN.finditer(text):
        require(match.start() == pos, 'unparsed SDF text')
        pos = match.end()
        value = match.group()
        if value.isspace() or value.startswith(('//', '/*')):
            continue
        require(not ended, 'trailing SDF content')
        if value == '(':
            if not stack:
                require(not started, 'multiple SDF roots')
                started = True
            stack.append([])
        elif value == ')':
            require(bool(stack), 'unbalanced SDF close')
            node = stack.pop()
            require(bool(node) or (stack and stack[-1] and stack[-1][0] == 'IOPATH'
                                  and len(stack[-1]) >= 3), 'unexpected empty SDF expression')
            if not stack:
                require(node == ['DELAYFILE'], 'unexpected SDF root')
                ended = True
            elif len(stack) == 1:
                require(stack[0] == ['DELAYFILE'], 'unexpected SDF root')
                yield node
            else:
                stack[-1].append(node)
        else:
            require(bool(stack), 'SDF atom outside expression')
            stack[-1].append(json.loads(value) if value.startswith('"') else value)
    require(pos == len(text) and ended and not stack, 'incomplete SDF expression')


def netlist(data):
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', data.decode(), flags=re.S)
    require(re.findall(r'\bmodule\s+(\w+)', text) == [TOP], 'unexpected netlist modules')
    cells, ports = {}, set()
    for statement in text.split(';'):
        statement = statement.strip()
        if not statement:
            continue
        if statement.startswith(('module ', 'wire ', 'endmodule')):
            continue
        direction = re.fullmatch(r'(input|output)\s+(?:\[(\d+):(\d+)\]\s+)?(\w+)', statement)
        if direction:
            _, high, low, name = direction.groups()
            ports.update([name] if high is None else [f'{name}[{i}]' for i in range(int(low), int(high)+1)])
            continue
        cell = re.fullmatch(r'(sg13cmos5l_\w+)\s+(' + IDENT + r')\s*\((.*)\)', statement, re.S)
        require(cell is not None, 'unsupported flat netlist statement: ' + statement[:80])
        kind, name, body = cell.groups()
        name = name.lstrip('\\')
        require(name not in cells, 'duplicate netlist instance: ' + name)
        pins = {}
        matches = list(re.finditer(r'\.(\w+)\s*\(([^()]*)\)', body))
        residue = re.sub(r'\.(\w+)\s*\(([^()]*)\)', '', body)
        require(not residue.strip(' \t\r\n,'), 'unsupported pin connection syntax')
        for match in matches:
            pin, net = match.groups()
            require(pin not in pins, 'duplicate instance pin')
            pins[pin] = net.strip().lstrip('\\')
        require(bool(pins) or kind in OMITTED_TYPES, 'timed instance has no parsed pins')
        cells[name] = {'type': kind, 'pins': pins}
    require(len(cells) > 0 and len(ports) == 43, 'unexpected cell/port inventory')
    return cells, ports



def model_ports(data):
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', data.decode(), flags=re.S)
    models = {}
    for kind, declarations, body in re.findall(r'\bmodule\s+(sg13cmos5l_\w+)\s*\((.*?)\);(.*?)\bendmodule', text, re.S):
        require(kind not in models, 'duplicate model type')
        ports = {pin.strip() for pin in declarations.split(',') if pin.strip()}
        outputs = set()
        for values in re.findall(r'\boutput\s+([^;]+);', body):
            outputs.update(pin.strip() for pin in values.split(','))
        require(outputs <= ports, 'unsupported model output declaration')
        models[kind] = {'ports': ports, 'outputs': outputs}
    require(bool(models), 'no model port declarations')
    return models


def one(nodes, key):
    found = [node for node in nodes if isinstance(node, list) and node and node[0] == key]
    require(len(found) == 1, 'expected one ' + key)
    return found[0][1:]


def walk(node, parent=None, position=None):
    """Visit every expression, refusing wrappers with a list in the head slot.

    Empty reset-delay slots are the one retained exception. Previously a
    list-headed expression silently skipped its first child and hid bad arcs.
    """
    if isinstance(node, list):
        if not node:
            require(parent == 'IOPATH' and position >= 3, 'unexpected empty SDF expression')
            return
        require(isinstance(node[0], str), 'list-headed SDF expression')
        yield node
        for index, child in enumerate(node[1:], 1):
            if isinstance(child, list):
                yield from walk(child, node[0], index)


def tagged(node, allowed):
    require(isinstance(node, list) and bool(node) and isinstance(node[0], str),
            'list-headed or empty SDF expression')
    require(node[0] in allowed, 'unexpected SDF entry: ' + node[0])


def delay_value(value, allow_empty=False):
    require(isinstance(value, list), 'delay value must be an expression')
    if not value:
        require(allow_empty, 'unexpected empty delay value')
        return
    # Validate the retained scalar-triple shape, not timing semantics.
    require(len(value) == 1 and isinstance(value[0], str)
            and re.fullmatch(r'[+-]?\d+\.\d+:[+-]?\d+\.\d+:[+-]?\d+\.\d+', value[0]),
            'unsupported delay-value shape')


def condition_shape(value):
    if isinstance(value, list):
        require(bool(value) and isinstance(value[0], str), 'list-headed condition')
        for child in value:
            condition_shape(child)
    else:
        require(isinstance(value, str) and re.fullmatch(r"(?:[A-Za-z_]\w*|==|&&|\|\||1'b[01])", value),
                'unsupported condition token')
        require(value not in EXPECTED_ENTRIES, 'SDF entry inside condition')


def cell_shape(node):
    """Accept only the retained OpenSTA hierarchy; no ignored containers."""
    tagged(node, {'CELL'})
    require(all(isinstance(child, list) and child and isinstance(child[0], str)
                for child in node[1:]), 'invalid CELL child')
    tags = [child[0] for child in node[1:]]
    require(tags in (['CELLTYPE', 'INSTANCE', 'DELAY'],
                     ['CELLTYPE', 'INSTANCE', 'DELAY', 'TIMINGCHECK']), 'invalid CELL shape')
    require(len(node[1]) == 2 and isinstance(node[1][1], str), 'invalid CELLTYPE shape')
    require(len(node[2]) in (1, 2) and all(isinstance(x, str) for x in node[2]),
            'invalid INSTANCE shape')
    delay = node[3]
    require(len(delay) == 2, 'invalid DELAY shape')
    absolute = delay[1]
    tagged(absolute, {'ABSOLUTE'})
    require(len(absolute) > 1, 'empty ABSOLUTE')
    top = len(node[2]) == 1
    for entry in absolute[1:]:
        tagged(entry, {'INTERCONNECT'} if top else {'IOPATH', 'COND'})
        if entry[0] == 'COND':
            require(len(entry) >= 3, 'invalid COND shape')
            for value in entry[1:-1]:
                condition_shape(value)
            entry = entry[-1]
            tagged(entry, {'IOPATH'})
        require(len(entry) in (4, 5), 'invalid delay-entry shape')
        if entry[0] == 'INTERCONNECT':
            require(all(isinstance(x, str) for x in entry[1:3]), 'invalid INTERCONNECT endpoints')
            allow_empty = False
        else:
            input_pin, output_pin = [port_name(value) for value in entry[1:3]]
            allow_empty = input_pin == 'RESET_B' and output_pin == 'Q'
        for value in entry[3:]:
            delay_value(value, allow_empty)
    if len(node) == 5:
        checks = node[4]
        require(not top and len(checks) > 1, 'invalid TIMINGCHECK location/shape')
        for entry in checks[1:]:
            tagged(entry, {'SETUP', 'HOLD', 'RECOVERY', 'REMOVAL', 'WIDTH'})
            require(len(entry) == (3 if entry[0] == 'WIDTH' else 4), 'invalid timing-check shape')
            for value in entry[1:-1]:
                port_name(value)
            delay_value(entry[-1])


def port_name(value):
    if isinstance(value, list):
        require(len(value) == 2 and value[0] in ('posedge', 'negedge')
                and isinstance(value[1], str), 'unsupported port edge')
        return value[1]
    require(isinstance(value, str), 'invalid SDF port')
    return value


def header_check(headers, corner):
    require(set(headers) == {'SDFVERSION', 'DESIGN', 'DATE', 'VENDOR', 'PROGRAM', 'VERSION',
                             'DIVIDER', 'VOLTAGE', 'PROCESS', 'TEMPERATURE', 'TIMESCALE'},
            'unexpected header inventory')
    for key, expected in [('SDFVERSION', '3.0'), ('DESIGN', TOP), ('DIVIDER', '.'),
                          ('TIMESCALE', '1ns'), ('PROGRAM', 'STA'), ('VERSION', '2.7.0'),
                          ('VENDOR', 'Parallax')]:
        require(headers.get(key) == [expected], 'unexpected header ' + key)
    voltage, temperature = CORNERS[corner]
    for key, expected in [('VOLTAGE', voltage), ('TEMPERATURE', temperature)]:
        values = headers.get(key)
        require(isinstance(values, list) and len(values) == 1, 'missing corner header ' + key)
        triple = values[0].split(':')
        require(len(triple) == 3 and triple[1] == '' and float(triple[0]) == expected
                and float(triple[2]) == expected, 'corner header differs: ' + key)
    require(headers.get('PROCESS') == ['1.000::1.000'], 'unexpected PROCESS header')
    require(len(headers.get('DATE', [])) == 1, 'missing DATE')


def inventory(data, corner, cells, ports, models, expected_hash):
    require(sha(data) == expected_hash, 'SDF hash differs')
    text = data.decode()
    headers, seen, counts = {}, {}, Counter()
    connections = set()
    disconnected_arc_outputs = set()
    top_count = 0

    def endpoint(value):
        if '.' not in value:
            require(value in ports, 'unknown top port: ' + value)
            return value
        instance, pin = value.rsplit('.', 1)
        require(instance in cells, 'unknown interconnect instance: ' + instance)
        require(pin in cells[instance]['pins'], 'unknown interconnect pin: ' + value)
        net = cells[instance]['pins'][pin]
        require(bool(net), 'interconnect names disconnected pin: ' + value)
        return net

    for node in children(text):
        require(bool(node) and isinstance(node[0], str), 'list-headed SDF expression')
        if node[0] != 'CELL':
            require(not seen and top_count == 0 and node[0] not in headers, 'late or duplicate header')
            require(len(node) == 2 and isinstance(node[1], str), 'invalid header shape')
            headers[node[0]] = node[1:]
            continue
        cell_shape(node)
        if top_count == 0:
            header_check(headers, corner)
        kind, = one(node, 'CELLTYPE')
        instance = one(node, 'INSTANCE')
        if not instance:
            require(kind == TOP and top_count == 0, 'unexpected top CELL')
            top_count += 1
            name = ''
        else:
            require(top_count == 1 and len(instance) == 1, 'invalid instance declaration')
            name = instance[0]
            require(name in cells, 'unknown SDF instance: ' + name)
            require(name not in seen, 'duplicate SDF instance: ' + name)
            require(cells[name]['type'] == kind, 'SDF cell type differs: ' + name)
            seen[name] = kind
        for entry in walk(node):
            tag = entry[0]
            if tag in ('CELL', 'DELAY', 'ABSOLUTE', 'COND', 'IOPATH', 'INTERCONNECT',
                       'TIMINGCHECK', 'SETUP', 'HOLD', 'RECOVERY', 'REMOVAL', 'WIDTH'):
                counts[tag] += 1
            if tag == 'INTERCONNECT':
                require(name == '' and len(entry) in (4, 5), 'invalid INTERCONNECT shape/location')
                source, sink = entry[1:3]
                require((source, sink) not in connections, 'duplicate interconnect')
                connections.add((source, sink))
                require(endpoint(source) == endpoint(sink), 'interconnect net differs: ' + source + ' -> ' + sink)
            if tag == 'IOPATH':
                counts['empty_IOPATH_delay_values'] += sum(value == [] for value in entry[3:])
                require(name != '' and len(entry) in (4, 5), 'invalid IOPATH shape/location')
                for value in entry[1:3]:
                    pin = port_name(value)
                    require(kind in models and pin in models[kind]['ports'], 'IOPATH pin absent from model: ' + name)
                    if pin not in cells[name]['pins'] or not cells[name]['pins'][pin]:
                        require(re.fullmatch(r'clkload\d+', name) and pin in models[kind]['outputs'],
                                'unexpected unconnected IOPATH pin: ' + name + '.' + pin)
                        disconnected_arc_outputs.add(name + '.' + pin)
            if tag in ('SETUP', 'HOLD', 'RECOVERY', 'REMOVAL', 'WIDTH'):
                require(name != '', 'timing check outside instance')
                for value in entry[1:2 if tag == 'WIDTH' else 3]:
                    require(port_name(value) in cells[name]['pins'], 'timing-check pin absent: ' + name)
    require(top_count == 1, 'missing top CELL')
    expected = {name for name, cell in cells.items() if cell['type'] not in OMITTED_TYPES}
    require(set(seen) == expected, 'timed-instance inventory differs from netlist')
    require(dict(counts) == EXPECTED_ENTRIES, 'retained entry inventory differs')
    require(len(disconnected_arc_outputs) == 128, 'clock-load output exception count differs')
    normalized, dates = re.subn(r'\(DATE\s+"[^"\\]*"\)', '(DATE "<normalized>")', text)
    require(dates == 1, 'DATE normalization is not unique')
    return {'sha256': expected_hash, 'bytes': len(data), 'corner': corner,
            'headers': headers, 'entries': dict(sorted(counts.items())),
            'netlist_instances': len(cells), 'matched_timed_instances': len(seen),
            'omitted_netlist_types': dict(sorted(Counter(c['type'] for n,c in cells.items() if n not in seen).items())),
            'interconnect_endpoints_connected_to_same_net': len(connections),
            'disconnected_clock_load_arc_outputs': sorted(disconnected_arc_outputs),
            'instance_type_mapping_sha256': sha(json.dumps(seen, sort_keys=True).encode()),
            'date_normalized_sha256': sha(normalized.encode()),
            'timing_validation': False, 'simulator_annotation_coverage_established': False}
