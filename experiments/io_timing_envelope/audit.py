#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Audit recorded load/transition jobs, constraints, coverage and measured limits."""
import argparse
import json
from pathlib import Path
import re
import sys

from derive import derive, sha
from run import DRIVING, check


def load(p):return json.loads(p.read_text())


def coverage(text):
    text=re.sub(r'^%OL_METRIC.*\n','',text,flags=re.M)
    return (text.split('report_parasitic_annotation -report_unannotated',1)[1].split('max slew violation count',1)[0].strip(),
            text.rsplit('check_setup -verbose -unconstrained_endpoints -multiple_clock -no_clock -no_input_delay -loops -generated_clocks',1)[1].strip())


def normalize_sdc(text):
    lines=[]
    for line in text.splitlines():
        if line.startswith('set_input_transition '):continue
        if line.startswith('set_driving_cell ') and not line.endswith('[get_ports {clk}]'):continue
        if line.startswith('set_load '):line=re.sub(r'(set_load -pin_load )\S+',r'\g<1>0.0060',line)
        lines.append(line)
    return '\n'.join(lines)


def slew_report(text):
    rows={}
    for line in text.splitlines():
        m=re.fullmatch(r'(\S+) \^ ([\d.eE+-]+):([\d.eE+-]+) v ([\d.eE+-]+):([\d.eE+-]+)',line.strip())
        check(m is not None,'Unparsed slew line: '+line)
        check(m[1] not in rows,'Duplicate slew pin')
        rows[m[1]]=[float(m[i]) for i in range(2,6)]
    return rows


def net_report(text):
    rows={}
    for chunk in text.split('PORT ')[1:]:
        name,body=chunk.split('\n',1)
        check(name not in rows,'Duplicate endpoint net')
        cap=re.search(r'^ Total capacitance: ([^\n]+)',body,re.M)
        check(cap is not None,'Missing net total capacitance: '+name)
        # The configured ns/pF command units make this report capacitance pF.
        number=r'(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?'
        interval=re.fullmatch('('+number+')(?:-('+number+'))?',cap[1].strip())
        check(interval is not None,'Unexpected total capacitance range: '+cap[1])
        nums=[float(v) for v in interval.groups() if v is not None]
        check(0<=min(nums)<=max(nums) and (len(nums)==1 or nums[0]<=nums[1]),'Invalid capacitance interval')
        rows[name]={'total_cap_pf':nums,'report':body}
    return rows


def audit(run,ref):
    record=load(run/'result.json');check(record.get('schema')=='io-timing-envelope-run-v1' and record['status']=='executed','Study did not execute fully')
    source=run/'source/experiments/io_timing_envelope';plan=load(source/'plan.json')
    check(sha(source/'plan.json')==record['plan_sha256']==(source/'plan.sha256').read_text().strip(),'Plan digest mismatch')
    check(sha(source/'library-bounds.json')==plan['library_bounds_sha256'],'Bounds digest mismatch')
    check(sha(run/'source-manifest.json')==record['source_manifest_sha256'],'Source manifest mismatch')
    for name,digest in load(run/'source-manifest.json').items():check(sha(run/'source'/name)==digest,'Captured source changed: '+name)
    check(sha(run/'runtime.json')==record['runtime_sha256'],'Runtime hash mismatch')
    check(load(run/'runtime.json')==load(ref/'runtime/identity.json'),'Runtime identity differs')
    check(record['reference_archive_sha256']==plan['reference_archive_sha256'],'Reference identity differs')
    for name,digest in plan['input_hashes'].items():check(sha(ref/'input'/name)==digest,'Input changed: '+name)
    reference_record=load(run/'source/results/clock_envelope.json')
    check(reference_record['evidence']['sha256']==plan['reference_archive_sha256'],'Captured reference archive mismatch')
    check(sha(ref/'inventory.json')==reference_record['evidence']['inventory_sha256'],'Reference inventory identity mismatch')
    for name,item in load(ref/'inventory.json').items():
        file=ref/name
        check(sha(file)==item['sha256'] and file.stat().st_size==item['bytes'],'Reference observation changed: '+name)
    bounds=load(source/'library-bounds.json');check(derive(ref)==bounds,'Table derivation differs')
    expected={(case['name'],c) for case in plan['cases'] for c in plan['corners']}
    check(plan['cases'] and plan['corners'], 'Empty study plan')
    check(len(expected)==len(plan['cases'])*len(plan['corners']), 'Duplicate planned case or corner')
    check(len(record['jobs'])==len(expected) and {(j['case'],j['corner']) for j in record['jobs']}==expected,'Missing or duplicate job')
    rows=[];discrepancies=[];case_byname={c['name']:c for c in plan['cases']}
    controls={r['corner']:r for r in plan['original_control']}
    ports=set(bounds['endpoints']['inputs'])|set(bounds['endpoints']['outputs'])|{'clk'}
    typical=next(iter(bounds['libraries'].values()))['cells'];pinset=set(ports)
    for es in bounds['endpoints']['inputs'].values():pinset.update(e['instance']+'/'+e['pin'] for e in es)
    for es in bounds['endpoints']['outputs'].values():
        for e in es:
            pinset.add(e['instance']+'/'+e['pin'])
            pinset.update(e['instance']+'/'+p for p,d in typical[e['cell']].items() if d['direction']=='input')
    control_details={}
    for job in record['jobs']:
        name,corner=job['case'],job['corner'];case=case_byname[name];folder=run/name/corner;old=ref/'period-50'/corner
        check(job['returncode']==0 and not job['timeout'] and job['complete'] and not job['warnings'],'Runner failure retained')
        for key,file in [('log_sha256','sta.log'),('script_sha256','run.tcl'),('env_sha256','env.tcl')]:check(sha(folder/file)==job[key],'Job hash mismatch: '+file)
        log=(folder/'sta.log').read_text();check('IO_TIMING_ENVELOPE_COMPLETE' in log,'Missing completion marker')
        rawwarnings=[line for line in log.splitlines() if re.match(r'^(?:Error|Warning|\[ERROR|\[WARNING)',line)]
        check(rawwarnings==job['warnings']==[],'Raw solver warning/error detected')
        command=load(folder/'command.json')
        check(len(command)>20 and re.fullmatch(r'flex-io-[0-9a-f]{32}',command[3]) is not None,'Invalid task container identity')
        mount=command[14];check(mount.startswith('type=bind,source=') and mount.endswith(',target=/work'),'Unexpected output mount')
        original_out=mount[len('type=bind,source='):-len(',target=/work')]
        invoke="import subprocess,sys;sys.exit(subprocess.call(['sta','-no_splash','-exit',sys.argv[1]]))"
        expectedcommand=['docker','run','--name',command[3],'--rm','--pull','never','--network','none','--cpus','4','--memory','6g','--mount',f'type=bind,source={original_out},target=/work','--mount',f'type=bind,source={original_out}/reference-restoration/evidence/input,target=/input,readonly','--workdir','/work','--entrypoint','python3',plan['image'],'-c',invoke,f'/work/{name}/{corner}/run.tcl']
        check(command==expectedcommand,'Executed container command differs from bounded plan')
        parsed={k:float(v) for k,v in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$',log,re.M)};check(parsed==job['metrics'],'Metrics differ from raw log')
        reports=re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT',log,re.S)
        check(len({n for n,b in reports})==len(reports),'Duplicate split report')
        for filename,body in reports:check((folder/filename).read_text()==body,'Raw and split report differ: '+filename)
        relative=f'{name}/{corner}'
        env=(old/'env.tcl').read_text()+'\nset ::env(OUTPUT_CAP_LOAD) '+str(case['load_pf']*1000)+'\n'
        if case['input_transition_ns'] is not None:
            base=(ref/'runtime/base.sdc').read_text();check(base.count(DRIVING)==1,'Ambiguous original SDC stanza')
            check((folder/'base.sdc').read_text()==base.replace(DRIVING,'set_input_transition '+str(case['input_transition_ns'])+' $all_inputs_wo_clk_rst'),'Experimental SDC changed beyond input source')
            env+=f'set ::env(_SDC_IN) /work/{relative}/base.sdc\n'
        check((folder/'env.tcl').read_text()==env,'Environment has unexpected edits')
        script=(old/'run.tcl').read_text().replace('/work/period-50/'+corner+'/', '/work/'+relative+'/').replace('puts "CLOCK_ENVELOPE_COMPLETE"','')
        script+='\nputs "%OL_CREATE_REPORT endpoint-nets.rpt"\n'
        for port in sorted(ports):script+=f'puts {{PORT {port}}}\nreport_net -corner {corner} -digits 9 {{{port}}}\n'
        script+='puts "%OL_END_REPORT"\nputs "%OL_CREATE_REPORT endpoint-slews.rpt"\n'
        for pin in sorted(pinset):script+=f'sta::report_slews -corner {corner} {{{pin}}}\n'
        script+='puts "%OL_END_REPORT"\nputs "IO_TIMING_ENVELOPE_COMPLETE"\n'
        check((folder/'run.tcl').read_text()==script,'Executed Tcl script differs from planned construction')
        effective=(folder/'effective.sdc').read_text();previous=(old/'effective.sdc').read_text()
        check(normalize_sdc(effective)==normalize_sdc(previous),'Unexpected effective constraint change')
        lines=effective.splitlines()
        expectedloads={f'set_load -pin_load {case["load_pf"]:.4f} [get_ports {{{p}}}]' for p in bounds['endpoints']['outputs']}
        check(set(s for s in lines if s.startswith('set_load '))==expectedloads,'Actual output loads differ')
        actualtrans={s for s in lines if s.startswith('set_input_transition ')}
        drivers={s for s in lines if s.startswith('set_driving_cell ')}
        olddrivers={s for s in previous.splitlines() if s.startswith('set_driving_cell ')}
        if case['input_transition_ns'] is None:
            check(not actualtrans and drivers==olddrivers,'Unexpected source model change')
        else:
            expectedtrans={f'set_input_transition {case["input_transition_ns"]:.4f} [get_ports {{{p}}}]' for p in bounds['endpoints']['inputs']}
            check(actualtrans==expectedtrans,'Applied non-clock transitions differ')
            check(drivers=={s for s in olddrivers if s.endswith('[get_ports {clk}]')},'Clock driver changed or old data driver retained')
        samecoverage=coverage((folder/'checks.rpt').read_text())==coverage((old/'checks.rpt').read_text())
        propagated=not (folder/'unpropagated.rpt').read_text().strip()
        check(samecoverage and propagated,'Annotation/constraint/clock coverage changed')
        metric=lambda key:parsed[key+'__corner:'+corner]
        setup,hold=metric('timing__setup__ws'),metric('timing__hold__ws')
        electrical={n:int(metric('design__'+n+'_violation__count')) for n in ('max_slew','max_cap','max_fanout')}
        nets=net_report((folder/'endpoint-nets.rpt').read_text());slews=slew_report((folder/'endpoint-slews.rpt').read_text())
        check(set(nets)==ports and set(slews)==pinset,'Incomplete endpoint reports')
        if name=='control':
            check(abs(setup-controls[corner]['setup_worst_slack_ns'])<=0.0001 and abs(hold-controls[corner]['hold_worst_slack_ns'])<=0.0001,'Control slack failed reproduction')
            check(effective==previous,'Control effective SDC failed reproduction')
            control_details[corner]={'nets':nets,'slews':slews}
        else:
            check(nets['clk']==control_details[corner]['nets']['clk'] and slews['clk']==control_details[corner]['slews']['clk'],'Clock endpoint changed')
        lib=next(v for k,v in bounds['libraries'].items() if corner.removeprefix('nom_') in k)
        outside=[];output_caps={};changed_interfaces_inside=True
        for port,endpoints in bounds['endpoints']['outputs'].items():
            e=endpoints[0];data=lib['cells'][e['cell']][e['pin']]
            capaxes=[t['axes'][a] for t in data['tables'] for a in t['axes'] if t['variables']['variable_'+a]=='total_output_net_capacitance']
            low=max(a['minimum'] for a in capaxes);high=min(a['maximum'] for a in capaxes)
            vals=nets[port]['total_cap_pf'];output_caps[port]=vals
            if min(vals)<low or max(vals)>high:
                outside.append({'object':port,'quantity':'total_output_capacitance_pf','observed':vals,'table_range':[low,high]});changed_interfaces_inside=False
        for port,endpoints in bounds['endpoints']['outputs'].items():
            for e in endpoints:
                data=lib['cells'][e['cell']]
                axes=[t['axes'][a] for t in data[e['pin']]['tables'] for a in t['axes'] if t['variables']['variable_'+a]=='input_net_transition']
                low=max(a['minimum'] for a in axes);high=min(a['maximum'] for a in axes)
                for pin, detail in data.items():
                    if detail['direction']!='input':continue
                    path=e['instance']+'/'+pin;values=slews[path]
                    if min(values)<low or max(values)>high:
                        outside.append({'object':path,'port':port,'quantity':'output_driver_input_transition_ns','observed':values,'table_range':[low,high]})
        for port,endpoints in bounds['endpoints']['inputs'].items():
            for e in endpoints:
                pin=e['instance']+'/'+e['pin'];data=lib['cells'][e['cell']]
                axes=[t['axes'][a] for d in data.values() for t in d['tables'] for a in t['axes'] if t['variables']['variable_'+a]=='input_net_transition']
                low=max(a['minimum'] for a in axes);high=min(a['maximum'] for a in axes)
                vals=slews[pin]
                if min(vals)<low or max(vals)>high:
                    outside.append({'object':pin,'port':port,'quantity':'input_receiver_transition_ns','observed':vals,'table_range':[low,high]})
                    if case['input_transition_ns'] is not None:changed_interfaces_inside=False
        sv=int(metric('timing__setup_vio__count'));hv=int(metric('timing__hold_vio__count'))
        passed=setup>=0 and hold>=0 and sv==hv==0 and not any(electrical.values()) and changed_interfaces_inside
        row={'case':name,'corner':corner,'diagnostic_only':case['diagnostic_only'],'output_load_pf':case['load_pf'],'input_transition_ns':case['input_transition_ns'],'setup_worst_slack_ns':setup,'hold_worst_slack_ns':hold,'setup_violating_endpoints':sv,'hold_violating_endpoints':hv,'electrical_violations':electrical,'same_annotation_and_constraint_coverage':samecoverage,'all_clocks_propagated':propagated,'changed_interfaces_inside_tables':changed_interfaces_inside,'endpoint_table_exceptions':outside,'actual_output_total_cap_pf_range':[min(min(v) for v in output_caps.values()),max(max(v) for v in output_caps.values())],'actual_input_port_slew_ns_range':[min(min(slews[p]) for p in bounds['endpoints']['inputs']),max(max(slews[p]) for p in bounds['endpoints']['inputs'])],'meets_recorded_static_constraints':passed}
        row['prediction_matched']=(electrical['max_cap']>=18) if case['diagnostic_only'] else passed
        if not row['prediction_matched']:discrepancies.append({'case':name,'corner':corner,'prediction':case['prediction'],'observed':row})
        rows.append(row)
    result = {'schema':'io-timing-envelope-audit-v2','status':'completed','sta_jobs':len(rows),'rows':rows,'main_cases_pass':all(r['meets_recorded_static_constraints'] for r in rows if not r['diagnostic_only']),'cap_control_rejected_all_corners':all(r['electrical_violations']['max_cap']>=18 for r in rows if r['diagnostic_only']),'prediction_discrepancies':discrepancies,'reference_archive_sha256':plan['reference_archive_sha256'],'plan_sha256':record['plan_sha256'],'run_result_sha256':sha(run/'result.json'),'audit_sha256':sha(Path(__file__)),'limits':plan['limits']}
    result['integrity_status'] = 'verified'
    result['engineering_verdict'] = engineering_verdict(result)
    return result


def engineering_verdict(result):
    """An intact observation packet may still contain a rejected experiment."""
    rows = result['rows']
    main = [row for row in rows if not row['diagnostic_only']]
    controls = [row for row in rows if row['diagnostic_only']]
    reasons = []
    if not result['main_cases_pass'] or not main or not all(row['meets_recorded_static_constraints'] for row in main):
        reasons.append('One or more main cases do not meet the recorded static constraints.')
    if not result['cap_control_rejected_all_corners'] or not controls or not all(row['electrical_violations']['max_cap'] >= 18 for row in controls):
        reasons.append('The excessive-load control did not produce the required capacitance violations.')
    if result['prediction_discrepancies'] or not all(row['prediction_matched'] for row in rows):
        reasons.append('Measured observations disagree with the frozen predictions.')
    return {'status': 'rejected' if reasons else 'accepted', 'reasons': reasons,
            'main_cases': len(main), 'negative_control_cases': len(controls)}


def exit_code(result, integrity_only=False):
    return 0 if integrity_only or result['engineering_verdict']['status'] == 'accepted' else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--integrity-only', action='store_true',
                        help='Return success for intact observations even if engineering acceptance fails.')
    args = parser.parse_args()
    try:
        result = audit(args.run.resolve(), args.reference.resolve())
        code = exit_code(result, args.integrity_only)
    except (ValueError, KeyError, OSError) as exc:
        result = {'schema': 'io-timing-envelope-audit-v2', 'integrity_status': 'failed',
                  'engineering_verdict': {'status': 'not_evaluated'}, 'error': str(exc)}
        code = 1
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps(result, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())
