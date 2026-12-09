# SPDX-License-Identifier: Apache-2.0
"""Real-export regression cases for the SDF traversal correction."""
import importlib.util
import json
from pathlib import Path
import re

from audit import EXPECTED_ENTRIES, inventory, model_ports, netlist, require, sha


def first_expression(text, tag):
    start = text.find('(' + tag + ' ')
    require(start >= 0, 'control cannot find ' + tag)
    depth = 0
    for end in range(start, len(text)):
        if text[end] == '(':
            depth += 1
        elif text[end] == ')':
            depth -= 1
            if depth == 0:
                return start, end + 1, text[start:end + 1]
    raise ValueError('control found unclosed ' + tag)


def cases(data):
    text = data.decode()
    result = []
    for tag in ('INTERCONNECT', 'IOPATH'):
        start, end, expression = first_expression(text, tag)
        if tag == 'INTERCONNECT':
            match = re.match(r'\(INTERCONNECT\s+(\S+)\s+(\S+)', expression)
            require(match is not None and '.' in match[2], 'control expected instance sink')
            bad_pin = match[2].rsplit('.', 1)[0] + '.ABSENT_PIN'
            changed = expression[:match.start(2)] + bad_pin + expression[match.end(2):]
            error = 'unknown interconnect pin'
        else:
            match = re.match(r'\(IOPATH\s+(\S+)\s+(\S+)', expression)
            require(match is not None, 'control expected scalar IOPATH pins')
            changed = expression[:match.start(2)] + 'ABSENT_PIN' + expression[match.end(2):]
            error = 'IOPATH pin absent from model'
        label = tag.lower()
        for suffix, replacement, expected_error, old_accepts in [
                ('bad_pin', changed, error, False),
                ('wrapped_bad_pin', '(' + changed + ')', 'list-headed or empty SDF expression', True),
                ('deleted', '', 'retained entry inventory differs', True),
                ('unknown_wrapper', '(UNKNOWN ' + expression + ')', 'unexpected SDF entry', True)]:
            if tag == 'IOPATH' and suffix == 'deleted':
                # Remove one arc from a multi-arc cell, leaving valid hierarchy
                # so the inventory-count requirement is what rejects it.
                pair = re.search(r'\(IOPATH[^\n]+\)\n\s*\(IOPATH', text)
                require(pair is not None, 'control cannot find adjacent IOPATHs')
                line_end = text.index('\n', pair.start())
                mutated = (text[:pair.start()] + text[line_end:]).encode()
            else:
                mutated = (text[:start] + replacement + text[end:]).encode()
            result.append((label + '_' + suffix, mutated, expected_error, old_accepts))
    for tag in ('SETUP', 'WIDTH', 'COND'):
        start, end, _ = first_expression(text, tag)
        result.append((tag.lower() + '_deleted', (text[:start] + text[end:]).encode(),
                       'retained entry inventory differs', True))
    start, end, expression = first_expression(text, 'IOPATH')
    malformed = expression.replace('(0.', '((0.', 1)
    # A list-headed delay value was also outside the old walker's traversal.
    split = malformed.find(')')
    malformed = malformed[:split] + ')' + malformed[split:]
    result.append(('wrapped_delay_value', (text[:start] + malformed + text[end:]).encode(),
                   'unsupported delay-value shape', True))
    return result


def inputs(root):
    root = Path(root)
    cells, ports = netlist((root / 'inputs/local/netlist.v').read_bytes())
    models = model_ports((root / 'inputs/sg13cmos5l_stdcell.v').read_bytes())
    data = (root / 'inputs/local/nom_typ_1p20V_25C.sdf').read_bytes()
    return data, cells, ports, models


def check_regressions(data, cells, ports, models):
    outcomes = []
    for label, changed, expected_error, _ in cases(data):
        require(changed != data, 'regression changed no bytes')
        try:
            inventory(changed, 'nom_typ_1p20V_25C', cells, ports, models, sha(changed))
        except ValueError as exc:
            require(expected_error in str(exc), label + ': unexpected rejection: ' + str(exc))
            outcomes.append({'case': label, 'status': 'rejected_as_expected', 'reason': str(exc),
                             'input_sha256': sha(changed), 'hash_rebound': True})
        else:
            raise ValueError('regression incorrectly accepted: ' + label)
    return outcomes


def reproduce_original(root):
    """Load only the hash-verified historical auditor restored from its archive."""
    root = Path(root)
    source = root / 'auditor/audit.py'
    spec = importlib.util.spec_from_file_location('historical_sdf_inventory_audit', source)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    data, cells, ports, models = inputs(root)
    baseline = original.inventory(data, 'nom_typ_1p20V_25C', cells, ports, models, sha(data))
    require(baseline['entries'] == EXPECTED_ENTRIES, 'historical intact inventory differs')
    outcomes = []
    for label, changed, _, should_accept in cases(data):
        try:
            observed = original.inventory(changed, 'nom_typ_1p20V_25C', cells, ports, models, sha(changed))
        except ValueError as exc:
            require(not should_accept, label + ': historical defect no longer reproduced')
            outcomes.append({'case': label, 'status': 'rejected', 'reason': str(exc),
                             'input_sha256': sha(changed), 'hash_rebound': True})
        else:
            require(should_accept, label + ': expected historical direct-pin rejection')
            outcomes.append({'case': label, 'status': 'incorrectly_accepted',
                             'entries': observed['entries'], 'input_sha256': sha(changed),
                             'hash_rebound': True})
    return {'schema': 'sdf-original-checker-reproduction-v1', 'status': 'defect_reproduced',
            'historical_audit_sha256': sha(source.read_bytes()), 'input_sha256': sha(data),
            'intact_export': 'accepted_with_expected_inventory', 'cases': outcomes,
            'explanation': 'walk() skipped a nested list in the head position; entry counts were reported but not required.'}
