# SPDX-License-Identifier: Apache-2.0
"""Cross-bind retained hardware-limit packets; never execute their auditors."""
import hashlib
import json
import math
import tarfile

try:
    from tools.check_submission_index import BASELINE, RTL, digest, file_at, read_json, relative, require, unique_object
    from tools.evidence_source_policy import DOCUMENTATION_SOURCES, compare_source, validate_policy
    from tools.retained_source_versions import RETAINED, compare
except ModuleNotFoundError:  # Direct check_submission_index.py invocation.
    from check_submission_index import BASELINE, RTL, digest, file_at, read_json, relative, require, unique_object
    from evidence_source_policy import DOCUMENTATION_SOURCES, compare_source, validate_policy
    from retained_source_versions import RETAINED, compare

CORNERS = {"nom_fast_1p32V_m40C", "nom_slow_1p08V_125C", "nom_typ_1p20V_25C"}
NETLIST = "a2e9e592a68e114d3f5daf34e1c95585e80f6bb964d04e5b526b6b6575c2d061"
SPEF = "8cbf007ff7b15852225316572c47bc306b597cdcd4bd85dfde5daa318ab98cdc"
SDF_ENTRIES = {
    'ABSOLUTE': 30201, 'CELL': 30201, 'COND': 30992, 'DELAY': 30201,
    'HOLD': 9498, 'INTERCONNECT': 67028, 'IOPATH': 93207,
    'RECOVERY': 4749, 'REMOVAL': 4749, 'SETUP': 9498,
    'TIMINGCHECK': 4749, 'WIDTH': 14247, 'empty_IOPATH_delay_values': 4749,
}


class Archive:
    """Hash every regular member once, without extraction or executing code."""
    def __init__(self, path, files=None, inventory_sha256=None, count=None):
        self.files, self.json = {}, {}
        with tarfile.open(path, "r|gz") as bundle:
            for member in bundle:
                relative(member.name)
                require(member.isfile() and member.name not in self.files,
                        "unsafe or duplicate hardware-limit archive member: " + member.name)
                hasher, size, chunks = hashlib.sha256(), 0, []
                retain = member.name.endswith('.json')
                require(not retain or member.size <= 8 * 1024 * 1024, "oversized evidence JSON")
                stream = bundle.extractfile(member)
                for data in iter(lambda: stream.read(1024 * 1024), b''):
                    hasher.update(data); size += len(data)
                    if retain:
                        chunks.append(data)
                require(size == member.size, "truncated archive member: " + member.name)
                self.files[member.name] = dict(bytes=size, sha256=hasher.hexdigest())
                if retain:
                    self.json[member.name] = json.loads(b''.join(chunks), object_pairs_hook=unique_object)
        if files is None:
            require('inventory.json' in self.json, "missing hardware-limit inventory")
            require(self.files['inventory.json']['sha256'] == inventory_sha256,
                    "hardware-limit inventory digest differs")
            files = self.json['inventory.json']
            actual = {name: item for name, item in self.files.items() if name != 'inventory.json'}
        else:
            actual = self.files
        require(actual == files, "hardware-limit archive inventory differs")
        require(count is None or len(files) == count, "hardware-limit archive count differs")

    def same(self, name, value):
        require(self.json[name] == value, "standalone/archived evidence differs: " + name)

    def hash(self, name):
        return self.files[name]['sha256']


def descriptor(item, artifact):
    require(item['path'] == artifact['path'] and item['sha256'] == artifact['sha256'] and
            item['bytes'] == artifact['bytes'], "hardware-limit summary/archive binding differs")


def current_snapshot(root, packet, member, path, policy, documentation_drift, source_updates):
    # These five live documents already have their own archived/current policy.
    # A retained NOTICE for another package must not replace this packet's bytes.
    if path in RETAINED and path not in DOCUMENTATION_SOURCES:
        change = compare(root, path, packet.hash(member))
        if change is not None:
            source_updates.append(dict(change, kind='retained_historical_source'))
        return
    change = compare_source(root, path, packet.hash(member), policy)
    if change is not None:
        (documentation_drift if change['kind'] == 'documentation' else source_updates).append(change)


def source_snapshots(root, packet, prefix, policy=None, documentation_drift=None, source_updates=None):
    names = [name for name in packet.files if name.startswith(prefix + '/')]
    require(names, "missing hardware-limit source snapshots")
    if policy is not None:
        for name in names:
            relative_name = name[len(prefix) + 1:]
            current_snapshot(root, packet, name, relative_name, policy, documentation_drift, source_updates)
    return len(names)


def controls(items, count):
    require(len(items) == count and len({item['case'] for item in items}) == count and
            all(item['status'] == 'rejected_as_expected' for item in items),
            "hardware-limit rejection controls differ")


def sdf_report(report, packet, correction=False):
    require(report['schema'] == ('sdf-structural-inventory-v2' if correction else 'sdf-structural-inventory-v1') and
            report['status'] == 'passed_with_documented_limits' and report['engineering_baseline'] == BASELINE and
            report['netlist_sha256'] == NETLIST and report['hosted_run_id'] == '38198023828' and
            report['hosted_source_commit'] == '5e537ad857f2fd96554e14f0e3de3108ee21ecc8',
            "SDF report identity or scope differs")
    inventories = report['inventories']
    require(set(inventories) == {origin + '/' + corner for origin in ('local', 'hosted') for corner in CORNERS},
            "SDF inventory case coverage differs")
    for name, row in inventories.items():
        require(row['sha256'] == packet.hash('inputs/' + name + '.sdf') and
                row['bytes'] == packet.files['inputs/' + name + '.sdf']['bytes'], "SDF inventory/input binding differs")
        require(row['matched_timed_instances'] == 30200 and row['entries'] == SDF_ENTRIES and all(type(value) is int for value in row['entries'].values()) and
                row['interconnect_endpoints_connected_to_same_net'] == 67028,
                "SDF recorded structural coverage differs")
        require(len(set(row['disconnected_clock_load_arc_outputs'])) == 128 and
                row['simulator_annotation_coverage_established'] is False and row['timing_validation'] is False,
                "SDF timing claims or disconnected-load coverage differ")
    controls(report['negative_controls'], 7)
    if correction:
        controls(report['traversal_regression_controls'], 12)


def io_rows(audit, plan, jobs):
    """Check recorded outcomes and metric agreement, without solving timing."""
    specs = {item['name']: item for item in plan['cases']}
    require(len(specs) == len(plan['cases']) and set(specs) == {'control', 'load', 'slew', 'combined', 'cap-control'} and
            set(plan['corners']) == CORNERS and len(plan['corners']) == len(CORNERS), "I/O frozen plan coverage differs")
    expected = {(case, corner) for case in specs for corner in plan['corners']}
    rows = {(row['case'], row['corner']): row for row in audit['rows']}
    executed = {(job['case'], job['corner']): job for job in jobs}
    require(len(rows) == len(audit['rows']) == audit['sta_jobs'] == len(expected) and set(rows) == expected and
            len(executed) == len(jobs) == len(expected) and set(executed) == expected, "I/O case/corner coverage differs")
    main, negative = 0, 0
    for key, row in rows.items():
        spec, job = specs[key[0]], executed[key]
        require(job['complete'] is True and job['returncode'] == 0 and job['timeout'] is False and not job['warnings'],
                "I/O recorded execution is incomplete")
        require(row['diagnostic_only'] is spec['diagnostic_only'] and row['output_load_pf'] == spec['load_pf'] and
                row['input_transition_ns'] == spec['input_transition_ns'] and
                row['same_annotation_and_constraint_coverage'] is True and row['all_clocks_propagated'] is True,
                "I/O constraint or coverage claim differs")
        metrics = job['metrics']
        for kind in ('setup', 'hold'):
            for field, metric in ((kind + '_worst_slack_ns', 'timing__' + kind + '__ws'),
                                  (kind + '_violating_endpoints', 'timing__' + kind + '_vio__count')):
                value = row[field]
                require(type(value) in (int, float) and math.isfinite(value) and
                        value == metrics[metric + '__corner:' + key[1]], "I/O recorded timing metric differs")
        for kind, count in row['electrical_violations'].items():
            require(kind in ('max_cap', 'max_slew', 'max_fanout') and type(count) is int and count >= 0 and
                    count == metrics['design__' + kind + '_violation__count__corner:' + key[1]],
                    "I/O recorded electrical metric differs")
        require(set(row['electrical_violations']) == {'max_cap', 'max_slew', 'max_fanout'}, "missing I/O electrical checks")
        if spec['diagnostic_only']:
            negative += 1
            require(row['electrical_violations']['max_cap'] >= 18 and row['meets_recorded_static_constraints'] is False,
                    "I/O negative control was greenwashed")
        else:
            main += 1
            require(row['setup_worst_slack_ns'] >= 0 and row['hold_worst_slack_ns'] >= 0 and
                    row['setup_violating_endpoints'] == row['hold_violating_endpoints'] == 0 and
                    not any(row['electrical_violations'].values()) and row['changed_interfaces_inside_tables'] is True and
                    row['meets_recorded_static_constraints'] is True, "I/O main engineering verdict differs")
        require(row['prediction_matched'] is True, "I/O prediction discrepancy hidden")
    require(audit['main_cases_pass'] is True and audit['cap_control_rejected_all_corners'] is True and
            not audit['prediction_discrepancies'], "I/O audit verdict differs")
    return dict(status='accepted', reasons=[], main_cases=main, negative_control_cases=negative)


def check(root, record, artifact):
    require(record['scope'] == 'retained_hardware_limits_and_checker_corrections' and
            set(record['families']) == {'clock', 'sdf', 'io', 'sdf_followup', 'io_followup'},
            "required hardware-limit family missing")
    records, ids = {}, {}
    documentation_drift, source_updates = [], []
    require('source_policy' in record, 'required hardware-limit source policy missing')
    policy_artifact = artifact(record['source_policy'])
    require(policy_artifact['path'] == 'results/evidence_source_policy.json', 'hardware-limit source policy path differs')
    policy = validate_policy(root)
    for family, roles in record['families'].items():
        ids[family] = {role: artifact(key) for role, key in roles.items()}
        records[family] = {role: read_json(file_at(root, item['path'])) for role, item in ids[family].items() if role != 'archive'}
    for key in record['entrypoints']:
        artifact(key)
    clock, sdf, io, sc, ic = (records[key] for key in ('clock','sdf','io','sdf_followup','io_followup'))
    schemas = {'clock': 'clock-envelope-evidence-v1', 'sdf': 'sdf-inventory-supplement-v1',
               'io': 'io-timing-envelope-evidence-v1', 'sdf_followup': 'sdf-inventory-checker-followup-v1',
               'io_followup': 'io-timing-envelope-followup-v1'}
    require(all(records[key]['summary']['schema'] == schema for key,schema in schemas.items()),
            "hardware-limit summary schema differs")
    packets = {}
    for family in ('clock', 'io', 'io_followup'):
        summary, archive = records[family]['summary'], ids[family]['archive']
        descriptor(summary['evidence'], archive)
        packets[family] = Archive(file_at(root, archive['path']), inventory_sha256=summary['evidence']['inventory_sha256'],
                                  count=summary['evidence']['files'])
        packets[family].same('audit.json', summary['audit'])
    for family in ('sdf','sdf_followup'):
        summary, archive = records[family]['summary'], ids[family]['archive']
        descriptor(summary['archive'], archive)
        packets[family] = Archive(file_at(root, archive['path']), files=summary['files'])
        packets[family].same('report.json', records[family]['report'])
        require(packets[family].hash('report.json') == ids[family]['report']['sha256'], "SDF standalone report bytes differ")
        fields = ('engineering_baseline', 'hosted_run_id', 'hosted_source_commit', 'netlist_sha256', 'limits', 'status')
        if family == 'sdf':
            fields += ('local_hosted_comparison',)
        for field in fields:
            require(summary[field] == records[family]['report'][field], "SDF summary/report field differs: " + field)
    cp, sp, ip, scp, icp = (packets[key] for key in ('clock','sdf','io','sdf_followup','io_followup'))
    require(clock['summary']['baseline_commit'] == io['summary']['baseline_commit'] == BASELINE and
            clock['summary']['production_rtl_changed'] is False and io['summary']['production_rtl_changed'] is False and
            io['summary']['supported_release_clock_hz'] == 20000000, "hardware-limit baseline/rating differs")
    require(io['summary']['required_reference_evidence'] == clock['summary']['evidence'], "I/O clock dependency differs")
    cr = clock['receipt']
    require(cr['schema'] == 'clock-envelope-restoration-v1' and cr['status'] == 'passed' and cr['solver_executed'] is False and
            cr['archive_sha256'] == ids['clock']['archive']['sha256'] and cr['files_checked'] == clock['summary']['evidence']['files'] and
            cr['baseline_reproduced_in_saved_run'] is True and cr['candidate_20ns_closed_in_saved_run'] is False and
            clock['summary']['audit']['baseline_reproduced'] is True and clock['summary']['audit']['candidate_20ns_closed'] is False,
            "clock restoration binding/verdict differs")
    require(cp.hash('input/design.nl.v') == NETLIST and cp.hash('input/design.nom.spef') == SPEF,
            "clock retained physical inputs differ")
    for name, identity in cp.json['input-manifest.json'].items():
        require(cp.hash('input/' + name) == (identity['sha256'] if isinstance(identity,dict) else identity), "clock input snapshot differs")
    sdf_report(sdf['report'], sp)
    require(sdf['summary']['inventories'] == sdf['receipt']['inventory_cases'] == 6 and
            sdf['receipt']['checked_files'] == len(sp.files) and sdf['receipt']['archive_sha256'] == ids['sdf']['archive']['sha256'] and
            sdf['receipt']['report_sha256'] == sp.hash('report.json') and sdf['receipt']['sdf_rejection_controls'] == 7,
            "original SDF restoration binding differs")
    require(sdf['receipt']['status'] == sdf['summary']['status'] == 'passed_with_documented_limits' and
            sdf['receipt']['limits'] == sdf['report']['limits'] == sdf['summary']['limits'], "SDF original limits/status differs")
    controls(sdf['receipt']['archive_rejection_controls'], 5)
    for name, identity in sp.json['capture.json']['files'].items():
        require(sp.files[name] == identity, "SDF captured input snapshot differs")
    require(sdf['report']['model_sha256'] == sp.hash('inputs/sg13cmos5l_stdcell.v') and
            all(sp.hash('inputs/' + origin + '/netlist.v') == NETLIST for origin in ('local','hosted')), "SDF source binding differs")
    scp.same('original-index.json', sdf['summary'])
    require(sc['summary']['original_index']['sha256'] == ids['sdf']['summary']['sha256'] and
            sc['summary']['original_index']['path'] == ids['sdf']['summary']['path'] and
            sc['summary']['original_archive'] == sdf['summary']['archive'], "SDF correction original-evidence link differs")
    sdf_report(sc['report'], sp, correction=True)
    require(sc['report']['inventories'] == sdf['report']['inventories'], "SDF corrected recorded observations differ")
    sr = sc['receipt']
    require(sr['original_archive_sha256'] == ids['sdf']['archive']['sha256'] and
            sr['followup_archive_sha256'] == ids['sdf_followup']['archive']['sha256'] and
            sr['report_sha256'] == scp.hash('report.json') and sr['inventory_cases'] == sc['summary']['inventories'] == 6 and
            sr['sdf_rejection_controls'] == sc['summary']['sdf_rejection_controls'] == 19 and
            sr['historical_incorrect_acceptances_reproduced'] == sc['summary']['historical_incorrect_acceptances_reproduced'] == 10 and
            sr['status'] == 'passed_with_documented_limits', "SDF corrected restoration binding differs")
    require(sr['checked_files'] == len(sp.files) + len(scp.files) and
            sr['limits'] == sc['report']['limits'] == sc['summary']['limits'], "SDF correction file count/limits differ")
    controls(sr['archive_rejection_controls'], 5)
    tests = sc['tests']
    require(tests['status'] == 'passed' and tests['identical_verification_receipts'] is True and
            tests['verification_sha256'] == ids['sdf_followup']['receipt']['sha256'] and
            tests['inventory_cases_per_run'] == 6 and tests['sdf_rejection_controls_per_run'] == 19 and
            tests['archive_rejection_controls_per_run'] == 5 and tests['historical_false_acceptances_per_run'] == 10 and
            len(tests['commands']) == 2 and ' -O ' in tests['commands'][1] and
            tests['normal_log_sha256'] == tests['optimized_log_sha256'], "SDF normal/optimized test receipt differs")
    require(tests['historical_result_files_unchanged'] ==
            {item['path']: item['sha256'] for item in ids['sdf'].values()}, "SDF tests changed historical identities")
    defect = scp.json['original-defect.json']
    require(defect['historical_audit_sha256'] == sp.hash('auditor/audit.py') and
            defect['input_sha256'] == sp.hash('inputs/local/nom_typ_1p20V_25C.sdf') and len(defect['cases']) == 12 and
            sum(row['status'] == 'incorrectly_accepted' for row in defect['cases']) == 10,
            "SDF historical failure observations missing")
    require(set(sc['summary']['auditor_sources']) == {'audit.py', 'run.py', 'verify.py', 'regressions.py', 'package_followup.py', 'README.md'} and
            len(sc['summary']['auditor_sources']) == 6, "SDF correction auditor inventory differs")
    for name in sc['summary']['auditor_sources']:
        current_snapshot(root, scp, 'auditor/' + name, 'experiments/sdf_inventory/' + name, policy, documentation_drift, source_updates)
    plan_name = 'source/experiments/io_timing_envelope/plan.json'
    plan = ip.json[plan_name]
    require(plan['baseline_commit'] == BASELINE and plan['clock_period_ns'] == 50 and plan['input_delay_ns'] == plan['output_delay_ns'] == 10,
            "I/O frozen operating constraints differ")
    for name, sha in plan['input_hashes'].items():
        require(cp.hash('input/' + name) == sha, "I/O reference input differs: " + name)
    for name, sha in ip.json['source-manifest.json'].items():
        require(ip.hash('source/' + name) == sha, "I/O retained source snapshot differs")
    require(io['summary']['audit']['plan_sha256'] == ip.hash(plan_name) and
            io['summary']['audit']['run_result_sha256'] == ip.hash('result.json') and
            ip.json['result.json']['source_manifest_sha256'] == ip.hash('source-manifest.json'), "I/O execution/source binding differs")
    verdict = io_rows(io['summary']['audit'], plan, ip.json['result.json']['jobs'])
    ir = io['receipt']
    require(ir['schema'] == 'io-timing-envelope-restoration-v1' and ir['status'] == 'passed' and ir['solver_executed'] is False and
            ir['archive_sha256'] == ids['io']['archive']['sha256'] and ir['reference_archive_sha256'] == ids['clock']['archive']['sha256'] and
            ir['packet_files_checked'] == io['summary']['evidence']['files'] and ir['sta_observations_audited'] == io['summary']['audit']['sta_jobs'],
            "original I/O restoration binding differs")
    require(ic['summary']['schema'] == 'io-timing-envelope-followup-v1' and ic['summary']['solver_executed'] is False and
            ic['summary']['original_evidence'] == io['summary']['evidence'] and
            ic['summary']['original_summary_sha256'] == ids['io']['summary']['sha256'], "I/O followup original-evidence link differs")
    icp.same('source-binding.json', ic['summary']['source_binding'])
    icp.same('verification.json', ic['receipt'])
    icp.same(plan_name, plan)
    require(ic['summary']['audit']['rows'] == io['summary']['audit']['rows'] and
            ic['summary']['audit']['plan_sha256'] == ip.hash(plan_name) and
            ic['summary']['audit']['run_result_sha256'] == ip.hash('result.json'), "I/O corrected recorded observations differ")
    require(io_rows(ic['summary']['audit'], plan, ip.json['result.json']['jobs']) == verdict and
            ic['summary']['engineering_verdict'] == ic['summary']['audit']['engineering_verdict'] == ic['receipt']['engineering_verdict'] == verdict and
            ic['summary']['integrity_status'] == ic['summary']['audit']['integrity_status'] == ic['receipt']['integrity_status'] == 'verified',
            "I/O corrected engineering verdict differs")
    require(ic['receipt']['schema'] == 'io-timing-envelope-restoration-v2' and ic['receipt']['solver_executed'] is False and ic['receipt']['archive_sha256'] == ids['io']['archive']['sha256'] and
            ic['receipt']['reference_archive_sha256'] == ids['clock']['archive']['sha256'] and
            ic['receipt']['packet_files_checked'] == io['summary']['evidence']['files'] and
            ic['receipt']['sta_observations_audited'] == len(ip.json['result.json']['jobs']) and
            ic['receipt']['source_binding_sha256'] == icp.hash('source-binding.json') and
            ic['receipt']['audit_sha256'] == icp.hash('audit.json'), "I/O corrected restoration binding differs")
    binding = ic['summary']['source_binding']
    require(binding['baseline_commit'] == BASELINE and binding['qualified_netlist_sha256'] == NETLIST and
            binding['qualified_nominal_spef_sha256'] == SPEF and binding['clock_period_ns'] == 50 and
            binding['supported_release_clock_hz'] == 20000000 and binding['status'] == 'verified', "I/O corrected source binding differs")
    for name, sha in {**binding['current_source_sha256'], **binding['checker_sha256']}.items():
        require(icp.hash('source/' + name) == sha, "I/O source-binding snapshot differs")
    require(all(binding['current_source_sha256'][name] == sha for name,sha in RTL.items()) and
            binding['qualified_submission']['qualification_sha256'] == sp.hash('inputs/physical_qualification.json'),
            "I/O qualified source relationship differs")
    test = icp.json['tests.json']
    require(test['status'] == 'passed' and test['tests'] >= 12 and test['failures'] == test['errors'] == test['skips'] == 0 and
            test['solver_executed'] is False and test['test_source_sha256'] == icp.hash('source/experiments/io_timing_envelope/test_verdict.py') and
            test['auditor_sha256'] == ic['summary']['audit']['audit_sha256'] == icp.hash('source/experiments/io_timing_envelope/audit.py'),
            "I/O checker regression binding differs")
    checkout = read_json(file_at(root, artifact(record['historical_checkout'])['path']))
    require(checkout['schema'] == 'hardware-limits-clean-checkout-v1' and checkout['status'] == 'passed' and
            checkout['verified_source_commit'] == '9ad75cffca386afaf77ff4ce99d84e369085b46f' and
            checkout['checkout_clean_before_and_after'] is True, "historical hardware checkout scope differs")
    checks = {item['name']: item for item in checkout['checks']}
    require(len(checkout['checks']) == len(checks) == 4 and set(checks) == {'hardware-binding','submission-index','sdf-restoration','io-restoration'} and
            all(item['exit_code'] == 0 for item in checks.values()), "historical hardware checkout coverage differs")
    require(checks['sdf-restoration']['result'] == sdf['receipt'] and checks['io-restoration']['result'] == io['receipt'] and
            checks['hardware-binding']['result'] == binding['qualified_submission'], "historical hardware checkout embedded receipt differs")
    old_index = checks['submission-index']['result']
    require(old_index['artifacts_verified'] == 45 and old_index['historical_records'] == 4 and
            old_index['retained_source_files_verified'] == 317 and old_index['simulation_rerun'] is False and
            old_index['physical_flow_rerun'] is False, "historical index receipt was relabeled as current")
    sources = source_snapshots(root, icp, 'source', policy=policy, documentation_drift=documentation_drift, source_updates=source_updates) + len(sc['summary']['auditor_sources'])
    sources += source_snapshots(root, ip, 'source') + source_snapshots(root, cp, 'supplement-source') + source_snapshots(root, sp, 'auditor')
    return dict(families_checked=5, source_files_verified=sources, sdf_inventories=6,
                sdf_rejection_controls=19, io_observations=len(ip.json['result.json']['jobs']),
                io_engineering_verdict=verdict['status'], historical_checkout_source=checkout['verified_source_commit'],
                historical_checkout_is_current_execution=False, solver_executed=False,
                documentation_drift=sorted(documentation_drift, key=lambda item: item['path']),
                source_policy_updates=sorted(source_updates, key=lambda item: item['path']))
