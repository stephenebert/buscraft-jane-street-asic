# SPDX-License-Identifier: Apache-2.0
"""Post-observation adapter for one exact serial-console printk collision.

This adapter originated after run02 began and is outside that run's frozen
manifest. Future reproductions may freeze it before execution, but must bind
its exact hash. The frozen plan, original auditor, DUT sources, binaries and
raw evidence are never edited. The original auditor runs unchanged first;
its report is retained, including parser failures when present.

Linux can append `random: fast init done` directly after a complete JSON
LI_REQUEST/LI_RESPONSE on the shared console. Only that exact suffix is split
into its own line. Other trailing content is rejected. All original auditor
checks remain active; the adapter knows no expected outcome or driver variant.
"""
import argparse
import copy
from contextlib import contextmanager
import hashlib
import importlib
import json
from pathlib import Path
import sys

from experiments.race_window import audit as frozen

SUFFIX = 'random: fast init done'
PREFIXES = ('LI_REQUEST ', 'LI_RESPONSE ')
ORIGINAL_OBSERVE = frozen.audit_observations


def normalize_console(console):
    """Return normalized text and an exact record of each changed raw line.

    When called on the raw UTF-8 file, hashes include its original CR/LF bytes.
    The auditor's normal text read has already normalized newline conventions;
    hashes for the final receipt are therefore obtained separately from bytes.
    """
    output = []; changes = []; decoder = json.JSONDecoder()
    for number, raw_line in enumerate(console.splitlines(keepends=True), 1):
        body = raw_line.rstrip('\r\n')
        ending = raw_line[len(body):]
        prefix = next((p for p in PREFIXES if body.startswith(p)), None)
        if prefix is None:
            output.append(raw_line)
            continue
        payload = body[len(prefix):]
        value, end = decoder.raw_decode(payload)
        frozen.require(isinstance(value, dict), 'console RPC JSON is not an object')
        trailing = payload[end:]
        if not trailing.strip():
            output.append(raw_line)
            continue
        frozen.require(trailing == SUFFIX, 'unrecognized trailing console text after complete RPC JSON')
        separator = ending or '\n'
        output.append(prefix + payload[:end] + separator + SUFFIX + ending)
        changes.append(dict(line_number=number,
                            raw_line_bytes_sha256=hashlib.sha256(raw_line.encode('utf-8')).hexdigest(),
                            record_type=prefix.strip(), rpc_id=value.get('id'),
                            json_bytes_sha256=hashlib.sha256(payload[:end].encode('utf-8')).hexdigest(),
                            exact_suffix=SUFFIX,
                            action='split exact kernel suffix into separate line; preserve JSON byte-for-byte'))
    return ''.join(output), changes


def audit_observations(obs, variant, spec, console):
    normalized, _ = normalize_console(console)
    return ORIGINAL_OBSERVE(obs, variant, spec, normalized)


@contextmanager
def adapted():
    """Patch only the in-memory entry point; never modify frozen source files."""
    frozen.require(frozen.audit_observations is ORIGINAL_OBSERVE, 'nested or already modified frozen auditor')
    frozen.audit_observations = audit_observations
    try:
        yield
    finally:
        frozen.audit_observations = ORIGINAL_OBSERVE


def normalization_inventory(directory):
    directory = Path(directory)
    suite = frozen.read(directory/'execution-summary.json')
    result = []
    for entry in suite['cases']:
        case = entry['variant']+'-'+entry['case_id']
        path = directory/case/'console.log'
        raw = path.read_bytes()
        normalized, changes = normalize_console(raw.decode('utf-8'))
        if changes:
            auditor_text, _ = normalize_console(path.read_text())
            result.append(dict(case=case, raw_console_sha256=hashlib.sha256(raw).hexdigest(),
                               normalized_console_utf8_sha256=hashlib.sha256(normalized.encode('utf-8')).hexdigest(),
                               normalized_auditor_text_sha256=hashlib.sha256(auditor_text.encode('utf-8')).hexdigest(),
                               raw_file_unchanged=True, changes=changes))
    return result


def check_preflight(manifest, original, plan_sha256, manifest_sha256, normalizations, adapter_sha256):
    """Bind the earlier report and disclose whether this adapter was frozen."""
    adapter_key = 'experiments/race_window/audit_console.py'
    pre_frozen = adapter_key in manifest
    if pre_frozen:
        frozen.require(manifest[adapter_key] == adapter_sha256, 'executed adapter differs from frozen adapter')
    frozen.require(original.get('plan_sha256') == plan_sha256, 'original report is not bound to this plan')
    frozen.require(original.get('source_manifest_sha256') == manifest_sha256,
                   'original report is not bound to this exact source snapshot')
    failures = original.get('qualification_failures', [])
    if original['status'] == 'qualified':
        frozen.require(pre_frozen, 'a post-observation adapter must retain the original failed report')
        frozen.require(not normalizations and not failures, 'qualified original report is inconsistent with normalization or failures')
    else:
        frozen.require(original['status'] == 'qualification_failed', 'unsupported original auditor status')
        frozen.require(failures and {f['case'] for f in failures} == {n['case'] for n in normalizations},
                       'original failure cases are not exactly those with the recognized suffix')
        frozen.require(all(f['error'].startswith('Extra data: line 1 column ') for f in failures),
                       'original report contains a failure outside the narrowly repaired parser case')
    return pre_frozen


def audit(directory, original_report):
    directory = Path(directory); original_report = Path(original_report)
    manifest = frozen.read(directory/'source-manifest.json')
    original = frozen.read(original_report)
    normalizations = normalization_inventory(directory)
    pre_frozen = check_preflight(manifest, original, frozen.sha(directory/'plan.json'),
                                frozen.sha(directory/'source-manifest.json'), normalizations,
                                frozen.sha(Path(__file__)))
    raw_hashes = {p: frozen.sha(directory/p) for n in normalizations for p in [n['case']+'/console.log']}
    with adapted():
        report = frozen.audit(directory)
    frozen.require(all(frozen.sha(directory/p) == h for p,h in raw_hashes.items()), 'raw console was modified')
    report['post_observation_parser_repair'] = dict(
        schema='race-window-exact-console-suffix-adapter-v1',
        historical_origin='Originally written after run02 console collisions were observed; original frozen auditor retained.',
        development_stage=('Adapter included in this run’s pre-execution source freeze' if pre_frozen else
                           'Added after this run began; outside its pre-execution source freeze'),
        adapter_was_frozen_for_this_run=pre_frozen,
        normalization_used=bool(normalizations),
        exact_allowed_suffix=SUFFIX,
        rule='Split only the exact known kernel printk suffix after a complete LI_REQUEST/LI_RESPONSE JSON object; reject all other trailing content.',
        untouched=['frozen prediction plan', 'original auditor source', 'DUT sources and binaries', 'raw console and wire evidence'],
        original_auditor_sha256=manifest['experiments/race_window/audit.py'],
        original_auditor_report_sha256=frozen.sha(original_report),
        original_auditor_report_path=str(original_report),
        original_auditor_report_status=original['status'],
        original_failed_report_sha256=frozen.sha(original_report) if original['status']=='qualification_failed' else None,
        original_failed_report_path=str(original_report) if original['status']=='qualification_failed' else None,
        adapter_source_sha256=frozen.sha(Path(__file__)),
        changed_line_count=sum(len(n['changes']) for n in normalizations),
        normalizations=normalizations,
        interpretation='A serial framing/parser repair, not a rerun or a change to timing predictions or observed driver outcomes.')
    return report


def preflight_controls():
    """Exercise clean future reproduction and strict historical repair paths."""
    plan_hash, manifest_hash, adapter_hash = 'a'*64, 'b'*64, 'c'*64
    frozen_map = {'experiments/race_window/audit_console.py': adapter_hash}
    failed = dict(status='qualification_failed', plan_sha256=plan_hash,
                  source_manifest_sha256=manifest_hash,
                  qualification_failures=[dict(case='collision-case', error='Extra data: line 1 column 36 (char 35)')])
    clean = dict(status='qualified', plan_sha256=plan_hash,
                 source_manifest_sha256=manifest_hash, qualification_failures=[])
    normalized = [dict(case='collision-case')]
    positive = []; negative = []

    def check(mapping, original, changes, current_hash=adapter_hash):
        return check_preflight(mapping, original, plan_hash, manifest_hash, changes, current_hash)

    for name, mapping, original, changes, expected in (
        ('historical post-observation repair retains exact parser failure', {}, failed, normalized, False),
        ('future pre-frozen adapter repairs exact collision', frozen_map, failed, normalized, True),
        ('future pre-frozen adapter accepts qualified clean original report', frozen_map, clean, [], True)):
        frozen.require(check(mapping, original, changes) is expected, 'wrong pre-frozen adapter classification')
        positive.append(dict(name=name, passed=True, adapter_was_frozen_for_this_run=expected))

    def reject(name, mapping, original, changes, current_hash=adapter_hash):
        try: check(mapping, original, changes, current_hash)
        except ValueError as error: negative.append(dict(name=name, rejected=True, reason=str(error)))
        else: raise AssertionError('invalid adapter provenance accepted: '+name)

    reject('changed adapter after future source freeze', frozen_map, failed, normalized, 'd'*64)
    altered=copy.deepcopy(failed); altered['plan_sha256']='e'*64
    reject('stale original report from another plan', {}, altered, normalized)
    altered=copy.deepcopy(failed); altered['source_manifest_sha256']='f'*64
    reject('stale original report from another source snapshot', {}, altered, normalized)
    reject('qualified original report despite required normalization', frozen_map, clean, normalized)
    reject('historical post-observation repair without retained failure', {}, clean, [])
    altered=copy.deepcopy(failed); altered['qualification_failures'][0]['case']='different-case'
    reject('original failed case does not match collision case', {}, altered, normalized)
    altered=copy.deepcopy(failed); altered['qualification_failures'][0]['error']='wrong wire bytes'
    reject('attempt to repair a non-parser qualification failure', {}, altered, normalized)
    return dict(positive=positive, negative=negative)


def controls(directory):
    """Run every frozen control through the adapter, plus narrow parser controls."""
    directory = Path(directory)
    tests = importlib.import_module('experiments.race_window.test_audit')
    original_test_observe = tests.audit_observations
    with adapted():
        tests.audit_observations = audit_observations
        try:
            report = tests.run(directory)
        finally:
            tests.audit_observations = original_test_observe
    plan = frozen.read(directory/'plan.json')
    spec = next(c for c in plan['cases'] if c['id']=='delay_0120us')
    case = directory/('old-'+spec['id'])
    obs = frozen.read(case/'wire/observations.json')
    console, _ = normalize_console((case/'console.log').read_text())
    baseline = ORIGINAL_OBSERVE(obs, 'old', spec, console)
    positive = []; negative = []

    def attach(prefix, suffix, alter_json=False):
        lines = console.splitlines(keepends=True)
        index = next(i for i, line in enumerate(lines) if line.startswith(prefix))
        body = lines[index].rstrip('\r\n'); ending = lines[index][len(body):]
        if alter_json:
            payload = json.loads(body[len(prefix):]); payload['id'] += 1
            body = prefix+json.dumps(payload, separators=(',', ':'))
        lines[index] = body+suffix+ending
        return ''.join(lines)

    for prefix in PREFIXES:
        result = audit_observations(obs,'old',spec,attach(prefix,SUFFIX))
        frozen.require(result == baseline, 'exact kernel suffix changed audited observations')
        positive.append(dict(name='accept exact kernel suffix after '+prefix.strip(), passed=True,
                             audited_result_identical=True))

    def reject(name, value):
        try:
            audit_observations(obs,'old',spec,value)
        except (ValueError, KeyError, IndexError) as error:
            negative.append(dict(name=name,rejected=True,reason=str(error)))
        else:
            raise AssertionError('unexpected console content accepted: '+name)
    reject('unknown trailing kernel text',attach('LI_RESPONSE ','unknown kernel text'))
    reject('allowed suffix followed by additional trailing text',attach('LI_RESPONSE ',SUFFIX+' extra'))
    reject('second JSON object after complete response',attach('LI_RESPONSE ','{}'))
    reject('alter response ID while attaching allowed suffix',attach('LI_RESPONSE ',SUFFIX,alter_json=True))
    report['parser_adapter_controls'] = dict(positive=positive,negative=negative,
        rule='Exact suffix is accepted without changing observations; unknown content and altered JSON still fail.')
    provenance = preflight_controls()
    report['provenance_adapter_controls'] = provenance
    report['total_rejected_count'] = report['rejected_count']+len(negative)+len(provenance['negative'])
    report['total_positive_control_count'] = len(report['positive_controls'])+len(positive)+len(provenance['positive'])
    report['adapter_source_sha256'] = frozen.sha(Path(__file__))
    report['development_stage'] = 'Parser adapter and its additional controls were written after the original console collision was observed.'
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    parser.add_argument('--original-report',type=Path,required=True,
                        help='retained unchanged-auditor report; a clean qualified report is accepted only for a pre-frozen adapter')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--controls-output',type=Path,required=True)
    args=parser.parse_args()
    for path in (args.output,args.controls_output): frozen.require(not path.exists(),'refusing existing report: '+str(path))
    try:
        report=audit(args.directory,args.original_report)
    except Exception as error:
        report=dict(schema='mcp23017-race-window-audit-v1',status='qualification_failed',error=str(error),
                    adapter_source_sha256=frozen.sha(Path(__file__)))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k in ('status','error','qualification_failures','prediction_discrepancies')}))
    if report['status']!='qualified': sys.exit(1)
    checks=controls(args.directory)
    args.controls_output.parent.mkdir(parents=True,exist_ok=True)
    args.controls_output.write_text(json.dumps(checks,indent=2)+'\n')
    print(json.dumps(dict(controls_status=checks['status'],rejected=checks['total_rejected_count'],
                         positive_controls=checks['total_positive_control_count'])))
