# SPDX-License-Identifier: Apache-2.0
"""Check the reviewed candidate class and its wait-floor change."""
import ast
import copy
import hashlib
from pathlib import Path


class CandidateGuardError(RuntimeError):
    pass


# Pin this small method's behavior, not source formatting or unrelated methods.
# Reviewed for explicit clock profiles: both sides use the same selected cycle
# conversion; this experiment remains 20 MHz only (enforced in client.run).
# Historical receipts retain their original source hashes.
EXPECTED_ADVANCE = '''
def _advance(self, clocks):
    if self.phase == "manual":
        return super()._advance(clocks)
    self._ownership()
    self.sleep_us(max(2, (clocks + self.clocks_per_us - 1) // self.clocks_per_us))
'''


def _without_docstring(body):
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        return body[1:]
    return body


def _method(source, class_name, candidate=False):
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise CandidateGuardError('controller source does not parse') from error
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    if candidate and [node.name for node in classes] != [class_name]:
        raise CandidateGuardError('ShorterWait must be the only module class')
    classes = [node for node in classes if node.name == class_name]
    if len(classes) != 1:
        raise CandidateGuardError('expected one ' + class_name + ' class')
    cls = classes[0]
    body = _without_docstring(cls.body)
    methods = [node for node in body
               if isinstance(node, ast.FunctionDef) and node.name == '_advance']
    if len(methods) != 1:
        raise CandidateGuardError('expected one ' + class_name + '._advance method')
    if candidate:
        expected_base = [ast.Name(id='ContinuousLoader', ctx=ast.Load())]
        if (len(body) != 1 or cls.decorator_list or cls.keywords
                or [ast.dump(base) for base in cls.bases]
                != [ast.dump(base) for base in expected_base]):
            raise CandidateGuardError('ShorterWait must only override _advance')
    method = copy.deepcopy(methods[0])
    method.body = _without_docstring(method.body)
    return method


def validate_sources(production_source, candidate_source):
    """Check syntax without importing either controller or touching the board."""
    expected = ast.parse(EXPECTED_ADVANCE).body[0]
    tree = ast.parse(production_source)
    bounded = [node for node in tree.body if isinstance(node, ast.ClassDef)
               and node.name == 'ContinuousLoader']
    if (len(bounded) != 1 or bounded[0].decorator_list or bounded[0].keywords
            or [ast.dump(base) for base in bounded[0].bases]
            != [ast.dump(ast.Name(id='ContinuousClockLoader', ctx=ast.Load()))]
            or any(isinstance(node, ast.FunctionDef) and node.name == '_advance'
                   for node in bounded[0].body)):
        raise CandidateGuardError('deployed _advance inheritance changed; review the latency candidate')
    production = _method(production_source, 'ContinuousClockLoader')
    if ast.dump(production) != ast.dump(expected):
        raise CandidateGuardError('deployed _advance changed; review the latency candidate')

    candidate = _method(candidate_source, 'ShorterWait', candidate=True)
    shorter = copy.deepcopy(expected)
    floors = [node.args[0] for node in ast.walk(shorter)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == 'max' and len(node.args) == 2
              and isinstance(node.args[0], ast.Constant)
              and type(node.args[0].value) is int and node.args[0].value == 2]
    if len(floors) != 1:
        raise CandidateGuardError('guard must identify exactly one 2 us wait floor')
    floors[0].value = 1
    if ast.dump(candidate) != ast.dump(shorter):
        raise CandidateGuardError('candidate must change only the wait floor from 2 us to 1 us')


def check_candidate(root):
    """Return source bindings only after the counterfactual check passes."""
    root = Path(root)
    paths = ('demo/asic-bringup/continuous.py',
             'experiments/controller_latency/client.py')
    sources = [(root / name).read_bytes() for name in paths]
    validate_sources(*(source.decode('utf-8') for source in sources))
    return dict(status='passed', change='ContinuousLoader._advance wait floor: 2 us to 1 us',
                sources={name: hashlib.sha256(source).hexdigest()
                         for name, source in zip(paths, sources)})
