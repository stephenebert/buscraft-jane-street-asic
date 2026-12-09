#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Candidate-only hosted smoke receipts; no network, upload or cached evidence API.

The core fixture's original 50 ns clock is changed only in a hashed derived copy.
Both derived fixtures assert actual 25 ns edge cadence. Production inputs stay put.
"""
import argparse
import csv
import hashlib
import importlib.util
from importlib import metadata
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CANDIDATE = 'experiments/hardware_extension/rtl/flex_core.v'
CANDIDATE_SHA = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
REF = 'refs/heads/buscraft-hardware-exploration'
REPOSITORY = 'stephenebert/buscraft'
MANIFEST = 'tools/hosted_candidate_tests.json'
WORKFLOW = 'docs/archive/workflows/hosted-smoke.yaml'
BASE_FILES = tuple('src/'+name for name in ('flex_core.v','flex_loader.v','flex_top.v','programmable_output.v','project.v'))
FIXTURES = ('core_tb.v', 'application_tb.v')
REQUIRED = (CANDIDATE, *BASE_FILES, MANIFEST, WORKFLOW, 'tools/hosted_candidate_smoke.py',
            'test/test_hosted_candidate_smoke.py', 'test/requirements.txt',
            'tools/protocol_program.py', 'tools/hardware_profile.py',
            'tools/firmware_timeout.py', 'tools/program_upload.py',
            'demo/asic-bringup/flex_host.py', 'demo/asic-bringup/hardware_identity.py',
            *( 'experiments/hardware_extension/'+p for p in ('run.py','firmware.py','README.md',*FIXTURES)))
SOFTWARE_FILE_INPUTS = (
    'experiments/spi_recovery/testbench.v',
    'experiments/jtag_flex/tap.v', 'experiments/jtag_flex/testbench.v',
    'experiments/application_sensor_paths/bridge_tb.v',
    'experiments/application_sensor_paths/plan.json',
    'experiments/max31855/profiles.json',
    'experiments/max31855_fault_display/plan.json',
    'experiments/checksum_recovery/plan.json',
    'experiments/checksum_recovery/testbench.v',
    'experiments/checksum_recovery/run.py',
    'experiments/checksum_recovery/schedule.py',
    'experiments/checksum_recovery_routed/plan.json',
    'experiments/checksum_recovery_routed/run.py',
)
REQUIRED += SOFTWARE_FILE_INPUTS


def require(ok, message):
    if not ok: raise ValueError(message)


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate JSON key: '+key);result[key] = value
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2)+'\n')


def git(root, *args):
    return subprocess.check_output(['git','-C',str(root),*args], stderr=subprocess.PIPE)


def selected_tests(root=ROOT):
    plan = read(root/MANIFEST)
    require(set(plan) == {'schema','modules','expected_test_ids'} and plan['schema']=='hosted-candidate-tests-v1', 'test manifest schema differs')
    for field in ('modules','expected_test_ids'):
        require(type(plan[field]) is list and plan[field] and len(plan[field])==len(set(plan[field]))
                and all(type(v) is str and v for v in plan[field]), 'empty or duplicate '+field)
    require(all(re.fullmatch(r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+', name) for name in plan['modules']), 'invalid module name')
    return plan


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite): yield from flatten(item)
        else: yield item


def collect_tests(plan, root=ROOT):
    """Resolve repository tests even when Python ships its own test package."""
    prior = importlib.util.find_spec('test')
    previous = dict(origin=None if prior is None else prior.origin,
                    paths=[] if prior is None else list(prior.submodule_search_locations or ()))
    test_path = str((root/'test').resolve())
    package = types.ModuleType('test')
    package.__package__ = 'test'
    package.__path__ = [test_path]
    package.__spec__ = importlib.util.spec_from_loader('test', loader=None, is_package=True)
    package.__spec__.submodule_search_locations = package.__path__
    # An earlier namespace directory does not outrank a later regular package.
    # Bind this runner's test namespace explicitly, preserving module/test IDs.
    existing = sys.modules.get('test')
    existing_paths = {str(Path(path).resolve()) for path in getattr(existing, '__path__', ())}
    if existing_paths != {test_path}:
        sys.modules['test'] = package
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(plan['modules'])
    ids = [test.id() for test in flatten(suite)]
    expected = plan['expected_test_ids']
    sources, source_errors = {}, []
    for name in plan['modules']:
        module = sys.modules.get(name)
        actual = getattr(module, '__file__', None)
        wanted = (root/Path(*name.split('.'))).with_suffix('.py').resolve()
        if actual is None or Path(actual).resolve() != wanted:
            source_errors.append(dict(module=name, expected=str(wanted), actual=actual))
        else:
            sources[name] = str(wanted)
    diagnostics = dict(expected_count=len(expected), actual_count=len(ids),
        missing=sorted(set(expected)-set(ids)), unexpected=sorted(set(ids)-set(expected)),
        duplicates=sorted(name for name in set(ids) if ids.count(name)>1),
        loader_errors=loader.errors, source_errors=source_errors, module_sources=sources,
        prior_test_package=previous, bound_test_path=test_path)
    diagnostics['status'] = ('passed' if not any(diagnostics[key] for key in
        ('missing','unexpected','duplicates','loader_errors','source_errors')) else 'failed')
    return suite, diagnostics


def check_software(result, expected_ids):
    require(result['status']=='passed', 'software execution failed')
    actual = result['cases']
    require(type(actual) is list and len(actual)==len(expected_ids), 'software case count differs')
    names = [item['id'] for item in actual]
    require(len(names)==len(set(names)) and set(names)==set(expected_ids), 'software case identities differ')
    require(all(item['status']=='passed' for item in actual), 'software skip/failure/error/non-success')
    require(result['tests_run']==len(expected_ids) and result['errors']==[], 'software tests incomplete')


def software_source_hashes(plan):
    """Include subprocess and file-read inputs that imports alone cannot capture."""
    names = set(REQUIRED) | set(SOFTWARE_FILE_INPUTS)
    names.update(str(Path(*module.split('.')).with_suffix('.py')) for module in plan['modules'])
    if 'experiments.clock40_recovery.test_migration' in plan['modules']:
        from experiments.application_recovery_paths import run as recovery
        names.update(recovery.sources())
        names.update(str(path.relative_to(ROOT)) for path in
                     (ROOT/'experiments/clock40_recovery').iterdir() if path.is_file())
    for module in tuple(sys.modules.values()):
        file=getattr(module,'__file__',None)
        if not file:continue
        path=Path(file).resolve()
        if path.is_relative_to(ROOT) and path.is_file() and not path.is_relative_to(ROOT/'build'):
            names.add(str(path.relative_to(ROOT)))
    return {name:digest(ROOT/name) for name in sorted(names)}


class ObservedResult(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.records=[];self.by_id={}
    def startTest(self,test):
        super().startTest(test);record=dict(id=test.id(),status='incomplete')
        self.records.append(record);self.by_id[test.id()]=record
    def mark(self,test,status): self.by_id[test.id()]['status']=status
    def addSuccess(self,test): self.mark(test,'passed');super().addSuccess(test)
    def addFailure(self,test,err): self.mark(test,'failed');super().addFailure(test,err)
    def addError(self,test,err): self.mark(test,'error');super().addError(test,err)
    def addSkip(self,test,reason): self.mark(test,'skipped');super().addSkip(test,reason)
    def addExpectedFailure(self,test,err): self.mark(test,'expected_failure');super().addExpectedFailure(test,err)
    def addUnexpectedSuccess(self,test): self.mark(test,'unexpected_success');super().addUnexpectedSuccess(test)
    def addSubTest(self,test,subtest,err):
        if err is not None:self.mark(test,'failed')
        super().addSubTest(test,subtest,err)


def software(output):
    require(not sys.flags.optimize, 'Python optimization disables assertions')
    output.mkdir(parents=True,exist_ok=True)
    require(not (output/'software.json').exists() and not (output/'collection.json').exists(),
            'preserve existing software and collection receipts')
    plan=selected_tests();suite,collection=collect_tests(plan)
    save(output/'collection.json',collection)
    print('BUSCRAFT_CANDIDATE_COLLECTION '+json.dumps(collection,separators=(',',':')))
    require(collection['status']=='passed', 'test collection failed; see exact IDs/imports/sources in collection receipt')
    before_sources=software_source_hashes(plan)
    stream=io.StringIO();run=unittest.TextTestRunner(stream=stream,verbosity=2,resultclass=ObservedResult).run(suite)
    (output/'software.log').write_text(stream.getvalue());print(stream.getvalue(),end='')
    sources=software_source_hashes(plan)
    result=dict(schema='hosted-candidate-software-v1',status='passed' if run.wasSuccessful() else 'failed',
        tests_run=run.testsRun,cases=run.records,errors=[str(v) for v in run.errors+run.failures],source_hashes=sources,
        log_sha256=digest(output/'software.log'),collection=collection,
        collection_sha256=digest(output/'collection.json'))
    try:
        require(all(sources.get(name)==value for name,value in before_sources.items()),
                'software sources changed during execution')
        check_software(result,plan['expected_test_ids'])
    except ValueError as error:result['status']='failed';result['errors'].append(str(error))
    save(output/'software.json',result)
    print('BUSCRAFT_CANDIDATE_SOFTWARE '+json.dumps(result,separators=(',',':')))
    return result['status']=='passed'


CLOCK_MONITOR = '''
 // Hosted-only derived observer: validate actual clock edges, not a period label.
 realtime hosted_last_rise=0;
 integer hosted_clock_edges=0;
 always @(posedge clk) begin
   if(hosted_clock_edges>0 && $realtime-hosted_last_rise != 25.0)
     $fatal(1,"HOSTED_CLOCK wrong actual period");
   hosted_last_rise=$realtime;hosted_clock_edges=hosted_clock_edges+1;
 end
 final begin
   $display("HOSTED_CLOCK period_ps=25000 edges=%0d",hosted_clock_edges);
 end
'''


def derive_fixture(text, kind):
    require(kind in FIXTURES and text.count('\nendmodule')==1, 'unexpected fixture module structure')
    if kind=='core_tb.v':
        anchor=' always #25 clk=~clk;'
        require(text.count(anchor)==1,'core clock anchor changed')
        text=text.replace(anchor,' always #12.5 clk=~clk;',1)
    else:
        require(text.count(' parameter real HALF_PERIOD_NS=25.0;')==1
                and text.count(' always #(HALF_PERIOD_NS) clk=~clk;')==1, 'application clock anchors changed')
    return text.replace('\nendmodule',CLOCK_MONITOR+'\nendmodule',1)


def clock_receipt(text):
    found=re.findall(r'^HOSTED_CLOCK period_ps=(\d+) edges=(\d+)$',text,re.M)
    require(len(found)==1 and int(found[0][0])==25000 and int(found[0][1])>7428,
            'missing, duplicate or wrong observed 25 ns clock receipt')
    return dict(period_ps=int(found[0][0]),edges=int(found[0][1]))


def rtl(output):
    require(not sys.flags.optimize,'Python optimization disables assertions')
    from experiments.hardware_extension import run as byte_run
    fixtures=output/'derived-fixtures';fixtures.mkdir(parents=True,exist_ok=False)
    derivation={}
    for name in ('run.py','firmware.py','README.md',*FIXTURES):
        original=ROOT/'experiments/hardware_extension'/name;target=fixtures/name
        if name in FIXTURES:target.write_text(derive_fixture(original.read_text(),name))
        else:shutil.copyfile(original,target)
        derivation[name]=dict(original='experiments/hardware_extension/'+name,original_sha256=digest(original),derived_sha256=digest(target))
    save(output/'derivation.json',derivation)
    original_here,original_argv=byte_run.HERE,sys.argv
    try:
        byte_run.HERE=fixtures
        sys.argv=['hardware_extension.run','--output',str(output/'rtl'),'--core',str(ROOT/CANDIDATE),'--clock-period-ns','25']
        code=byte_run.main()
    finally:byte_run.HERE=original_here;sys.argv=original_argv
    if code:return False
    result=check_rtl(ROOT,output)
    save(output/'candidate-rtl.json',result)
    print('BUSCRAFT_CANDIDATE_RTL '+json.dumps(result,separators=(',',':')))
    return True


def check_production_sources(root, report):
    from experiments.hardware_extension import run as byte_run
    binding = byte_run.production_source_binding(root)
    require(report['frozen_baseline'] == binding['frozen_baseline'] and
            report['frozen_rtl_hashes'] == binding['frozen_rtl_hashes'],
            'frozen git source binding differs')
    recorded = report.get('production_rtl_hashes')
    # Old receipts omitted this field only while production was the frozen RTL.
    if recorded is None and binding['production_rtl_hashes'] == binding['frozen_rtl_hashes']:
        recorded = report['frozen_rtl_hashes']
    require(recorded == binding['production_rtl_hashes'], 'actual production source binding differs')
    return binding


def check_rtl(root,output):
    from experiments.hardware_extension import run as byte_run
    report=read(output/'rtl/report.json');derivation=read(output/'derivation.json')
    require(report['status']=='pass' and report['application_kind']=='rtl-functional' and
            report['clock_period_ns']==25 and not report['application_only'] and
            report['compiled_from_snapshots'] is True and report['inputs_unchanged'] is True,'RTL execution incomplete or wrong kind')
    require(report['frozen_baseline']==BASELINE,'baseline identity differs')
    require(type(report['core']['cases']) is int and report['core']['cases']==7428 and
            type(report['application']['cases']) is int and report['application']['cases']==45,'candidate case count differs')
    candidate=str((root/CANDIDATE).resolve())
    require(digest(root/CANDIDATE)==CANDIDATE_SHA and report['source_hashes'][candidate]==CANDIDATE_SHA,'compiled candidate identity differs')
    for name,record in derivation.items():
        original=root/record['original'];derived=output/'derived-fixtures'/name
        require(digest(original)==record['original_sha256'] and digest(derived)==record['derived_sha256'],'fixture derivation hashes differ')
        expected=derive_fixture(original.read_text(),name) if name in FIXTURES else original.read_text()
        require(derived.read_text()==expected,'derived fixture differs from declared transformation')
    require(set(derivation)=={'run.py','firmware.py','README.md',*FIXTURES},'derivation inventory differs')
    for source,h in report['source_hashes'].items():
        require(digest(source)==h and digest(report['source_snapshots'][source])==h,'RTL source snapshot mismatch')
    candidate_snapshot=report['source_snapshots'][candidate]
    core_fixture=str((output/'derived-fixtures/core_tb.v').resolve())
    require(report['core_compile_command'][-2:]==[candidate_snapshot,report['source_snapshots'][core_fixture]],'core compiler did not use candidate/derived fixture')
    require('-Pbyte_ops_application_tb.HALF_PERIOD_NS=12.5' in report['application_compile_command'],'application clock parameter differs')
    require(report['application_compile_command'][-3:]==[report['source_snapshots'][str((root/p).resolve())] for p in (CANDIDATE,'src/flex_loader.v','src/flex_top.v')],'public top did not compile candidate core')
    for name,h in report['observation_hashes'].items():require(digest(output/'rtl'/name)==h,'RTL observation changed: '+name)
    production = check_production_sources(root, report)
    clocks={}
    for key in ('core','application'):
        text=(output/'rtl'/(key+'.log')).read_text();clocks[key]=clock_receipt(text)
        parsed=byte_run.parse_result(text,application=key=='application')
        require(all(report[key][k]==v for k,v in parsed.items()),'raw RTL result differs')
        require(parsed['assertions']>parsed['cases'],'insufficient actual assertion observations')
    cases=byte_run.cases();require(read(output/'rtl/cases.json')==cases,'application plan differs')
    with (output/'rtl/responses.csv').open() as stream:responses=list(csv.DictReader(stream))
    require(len(responses)==45,'application wire response count differs')
    for case,row in zip(cases,responses):
        require(row['case']==case['id'] and all(int(row[k],16)==case['expected'] for k in ('pin_response','host_snapshot','expected')),'application wire response differs from independent oracle')
    bits=(output/'rtl/uart-bits.txt').read_text().strip()
    require(len(bits)==report['application']['peer_cycles'],'peer capture length differs')
    uart=byte_run.decode_uart(bits)
    return dict(status='passed',candidate_core_sha256=CANDIDATE_SHA,clock_period_ps=25000,
        observed_clocks=clocks,core=report['core'],application=report['application'],application_case_ids=[c['id'] for c in cases],
        decoded_uart_frames=len(uart),frozen_rtl_hashes=production['frozen_rtl_hashes'],
        production_rtl_hashes=production['production_rtl_hashes'],derivation=derivation,
        report_sha256=digest(output/'rtl/report.json'),observation_hashes=report['observation_hashes'])


def source_identity(root, expected_sha, sources):
    require(re.fullmatch(r'[0-9a-f]{40}',expected_sha) is not None,'expected_sha must be exactly 40 lowercase hexadecimal characters')
    head=git(root,'rev-parse','HEAD').decode().strip();require(head==expected_sha,'checkout differs from expected_sha')
    require(os.environ.get('GITHUB_REPOSITORY')==REPOSITORY and os.environ.get('GITHUB_REF')==REF
            and os.environ.get('GITHUB_SHA')==expected_sha,'wrong hosted repository/ref/SHA')
    require(os.environ.get('BUSCRAFT_PRIVATE_REPOSITORY_VERIFIED')=='true','private repository guard missing')
    require(not git(root,'diff','--name-only','HEAD'),'tracked checkout changed during execution')
    require(set(REQUIRED)<=set(sources),'required source identities missing')
    for name,h in sources.items():
        path=root/name
        require(not Path(name).is_absolute() and '..' not in Path(name).parts and path.is_file(),'invalid source identity path')
        require(digest(path)==h==hashlib.sha256(git(root,'show','HEAD:'+name)).hexdigest(),'source differs from tested commit: '+name)
    return head


def summarize(root,output,expected_sha):
    result=dict(schema='buscraft-hosted-candidate-smoke-v1',status='failed',expected_sha=expected_sha,
        repository=os.environ.get('GITHUB_REPOSITORY'),ref=os.environ.get('GITHUB_REF'),errors=[],
        limits=['Bounded software and experimental candidate functional RTL only.',
                '7,428 core and 45 application cases use observed 25 ns periods; fixed-cycle UART baud is 312,500 here.',
                'Earlier hardware_extension core results used 50 ns; only these derived checks assert 25 ns.',
                'No full Linux, cached local evidence, routed gates, SDF, PDK, board, pads or silicon qualification.',
                'No cache or artifact uploads; these receipts are retained in Actions logs.'])
    try:
        require(not sys.flags.optimize,'Python optimization disables assertions')
        plan=selected_tests(root);software_result=read(output/'software.json')
        check_software(software_result,plan['expected_test_ids'])
        require(digest(output/'software.log')==software_result['log_sha256'],'software log changed')
        require(read(output/'collection.json')==software_result['collection'] and
                digest(output/'collection.json')==software_result['collection_sha256'] and
                software_result['collection']['status']=='passed','software collection receipt changed')
        result['software']=software_result
        result['rtl']=check_rtl(root,output)
        sources=software_result['source_hashes'];result['source_head']=source_identity(root,expected_sha,sources)
        result['source_hashes']=sources
        result['runtime']=dict(python=sys.version,packages={p:metadata.version(p) for p in ('cocotb','pytest','pyserial')})
        result['totals']=dict(software=len(plan['expected_test_ids']),software_skips=0,core_cases=7428,application_cases=45)
        result['status']='passed'
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,metadata.PackageNotFoundError) as error:
        result['errors'].append(str(error))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('software','rtl','summary'))
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--expected-sha',default=os.environ.get('EXPECTED_SHA',''))
    args=parser.parse_args();output=args.output.resolve()
    if args.command=='software':passed=software(output)
    elif args.command=='rtl':passed=rtl(output)
    else:
        report=summarize(ROOT,output,args.expected_sha);save(output/'summary.json',report)
        print('BUSCRAFT_CANDIDATE_RESULT_BEGIN');print(json.dumps(report,separators=(',',':')));print('BUSCRAFT_CANDIDATE_RESULT_END')
        passed=report['status']=='passed'
    return 0 if passed else 1


if __name__=='__main__':raise SystemExit(main())
