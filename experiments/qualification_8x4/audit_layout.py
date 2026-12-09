#!/usr/bin/env python3
"""Bind exported 8x4 views to fresh, three-corner post-route reports."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from run_layout import ROOT, TOP, IMAGE, PINS, PDK, RESIZER_SCRIPT, RESIZER_SHA, require, sha, write
from check_layout import CORNERS, exports, read

sys.path.insert(0, str(ROOT))
from experiments.hardware_physical import audit as prior
from tools import check_physical_reports as metrics_checker
from tools.check_buscraft_build import TIMING_FILES, verify
from experiments.qualification_8x4.stock_constraints import SIGNOFF_SHA, signoff_from_route


def check_sensor_output_repair(netlist):
    expected = {
        '_38045_': ('dfrbpq_1', {'Q': r'\engines[0].core.pins[1]'}),
        '_19801_': ('a22oi_1', {'B1': r'\engines[0].core.pins[1]'}),
        'hold13011': ('dlygate4sd3_1', {'A': r'\engines[0].core.pins[1]', 'X': 'net13010'}),
        'fanout3218': ('buf_1', {'A': 'net13010', 'X': 'net3218'}),
        '_19807_': ('nor2_2', {'A': 'net1529', 'B': '_04904_', 'Y': 'net13378'}),
        'wire13379': ('buf_2', {'A': 'net13378', 'X': 'uio_out[1]'}),
    }
    protected = {'_19795_': ('a22oi_1', 'B1'), '_19809_': ('a22oi_1', 'B1'),
                 '_19815_': ('a22oi_1', 'B1'), '_19822_': ('a22oi_1', 'B1'),
                 '_19828_': ('nand2_1', 'B'), '_25858_': ('o21ai_1', 'B1'),
                 '_25860_': ('a21oi_1', 'B1')}
    for name, (master, pin) in protected.items():
        expected[name] = (master, {pin: 'net3218'})
    for name, (master, pins) in expected.items():
        match = re.findall(r'^ sg13cmos5l_(\w+) ' + name + r' \(([^;]*)\);', netlist, re.MULTILINE)
        require(len(match) == 1 and match[0][0] == master, 'wrong cell in sensor output repair: ' + name)
        observed = {pin: net.strip() for pin, net in re.findall(r'\.(\w+)\(([^()]*)\)', match[0][1])}
        require(all(observed.get(pin) == net for pin, net in pins.items()),
                'wrong connection in sensor output repair: ' + name)
    return {'launch_pin': '_38045_/Q', 'output_mux_pin': '_19801_/B1',
            'preserved_sibling_pins': sorted(name + '/' + pin for name, (_, pin) in protected.items()),
            'driver': '_19807_', 'driver_master': 'sg13cmos5l_nor2_2', 'output': 'uio_out[1]'}


def critical(path):
    text = path.read_text()
    start = re.search(r'^Startpoint: (.+)$', text, re.MULTILINE)
    end = re.search(r'^Endpoint: (.+)$', text, re.MULTILINE)
    slack = re.search(r'^\s*(-?[0-9.]+)\s+slack \((MET|VIOLATED)\)', text, re.MULTILINE)
    require(start and end and slack, 'missing worst timing path: ' + str(path))
    return {'startpoint': start[1], 'endpoint': end[1], 'slack_ns': float(slack[1]),
            'report_sha256': sha(path)}


def container_identity(parent, prep):
    ids = subprocess.check_output(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'ancestor=' + IMAGE], text=True).split()
    candidates = json.loads(subprocess.check_output(['docker', 'inspect', *ids], text=True))
    matches = [c for c in candidates if {m['Destination']: m['Source'] for m in c['Mounts']}.get('/out') == str(parent)]
    require(len(matches) == 1, 'expected one retained flow container for this attempt')
    info = matches[0]
    state = info['State']
    require(info['Image'] == prep['image_id'] and state['Status'] == 'exited' and state['ExitCode'] == 0
            and not state['OOMKilled'] and not state['Error'], 'CAD runtime failed or image differs')
    mounts = {m['Destination']: (m['Source'], m['RW']) for m in info['Mounts']}
    require(mounts['/project'] == (str(parent / 'project'), False) and mounts['/out'] == (str(parent), True)
            and not mounts['/pdk'][1], 'flow source or write permissions differ')
    expected_mounts = {'/project', '/out', '/pdk'}
    if prep.get('sensor_output_eco'):
        require(prep['variant'] == 'identified-edge' and not prep.get('fanout_eco'),
                'sensor output repair requires the identified build only')
        hook = 'sensor_output_eco.tcl'
        wrapper = 'rsz_timing_postgrt.tcl'
        expected_mounts.add(RESIZER_SCRIPT)
        project = parent / 'project'
        require(prep['sensor_output_eco'] == {'source': hook, 'override': wrapper,
                'container_script': RESIZER_SCRIPT, 'upstream_resizer_script_sha256': RESIZER_SHA},
                'sensor output repair targets a different flow step or script')
        require(mounts.get(RESIZER_SCRIPT) == (str(project / wrapper), False)
                and prep['inputs_sha256'].get(hook) == sha(project / hook) == sha(Path(__file__).with_name(hook))
                and prep['inputs_sha256'].get(wrapper) == sha(project / wrapper),
                'sensor output repair mount or inputs differ')
        upstream_marker = b'# Re-DPL and GRT\n'
        inserted = f'source /project/{hook}\n\n'.encode() + upstream_marker
        script = (project / wrapper).read_bytes()
        require(script.count(inserted) == 1 and
                hashlib.sha256(script.replace(inserted, upstream_marker)).hexdigest() == RESIZER_SHA,
                'modified resizer script differs outside the single ECO hook')
        log, = parent.glob('run/*-openroad-resizertimingpostgrt/openroad-resizertimingpostgrt.log')
        witness = ('Buscraft ID4 sensor ECO: _38045_/Q drives _19801_/B1 directly; seven sibling loads '
                   'remain on fanout3218; _19807_ drives P1 using nor2_2')
        require(log.read_text().splitlines().count(witness) == 1, 'sensor output repair did not run exactly once')
    if prep.get('fanout_eco'):
        expected_mounts.add(RESIZER_SCRIPT)
        require(mounts[RESIZER_SCRIPT] == (str(parent / 'project/rsz_timing_postgrt.tcl'), False)
                and prep['fanout_eco']['upstream_resizer_script_sha256'] == RESIZER_SHA
                and sha(parent / 'project/fanout_eco.tcl') == sha(Path(__file__).with_name('fanout_eco.tcl')),
                'ECO hook, upstream script or mount differs')
        log, = parent.glob('run/*-openroad-resizertimingpostgrt/openroad-resizertimingpostgrt.log')
        require(log.read_text().count('Buscraft fanout repair split four mux loads') == 1, 'ECO evidence missing')
    require(set(mounts) == expected_mounts, 'unexpected flow mount')
    require((Path(mounts['/pdk'][0]) / 'ihp-sg13cmos5l/SOURCES').read_text().split() == ['IHP-Open-PDK', PDK],
            'mounted PDK differs')
    flow_cmd = prep['flow_command']
    require(flow_cmd.count('--cpus') == 1, 'missing or duplicate container CPU limit')
    quota = int(flow_cmd[flow_cmd.index('--cpus') + 1])
    require(quota in (2, 4), 'unexpected Docker CPU limit')
    require(info['Path'] == 'python3' and info['Args'] == prep['flow_command'][prep['flow_command'].index(IMAGE)+1:]
            and info['HostConfig']['NetworkMode'] == 'none' and info['HostConfig']['NanoCpus'] == quota * 1_000_000_000,
            'flow arguments or resource limits differ')
    return {'container_id': info['Id'], 'image_id': info['Image'], 'started': state['StartedAt'],
            'finished': state['FinishedAt'], 'exit_code': state['ExitCode'], 'oom_killed': state['OOMKilled'],
            'network': info['HostConfig']['NetworkMode'], 'mounts': mounts}


def audit(parent):
    root = parent / 'run'
    require(read(parent / 'exit.json')['returncode'] == 0, 'flow exit')
    prep = read(parent / 'preparation.json')
    for name, digest in prep['inputs_sha256'].items():
        require(sha(parent / 'project' / name) == digest, 'modified input: ' + name)
    identity_extra = {}
    stock_timing = bool(set(TIMING_FILES) & prep['inputs_sha256'].keys())
    profile = parent / 'project/source-receipt.json'
    if profile.exists() or prep['variant'] == 'identified-edge':
        require(prep['variant'] == 'identified-edge' and prep['inputs_sha256'].get('source-receipt.json') == sha(profile),
                'identified build profile is missing or mislabeled')
        receipt = read(profile)
        recorded = read(ROOT / 'experiments/prepared_bit/identified-upload.json')['prepared']
        expected_id = dict(magic=0xBCF1, loader_abi=0x0100, isa=3, features=0x003F, program_words=128, build_profile=4)
        require(receipt['hardware_identity'] == recorded['identity'] == expected_id,
                'layout profile differs from the public-port RTL test')
        require(receipt['profile'] == 'edge-shift-v1' and prep['synthesis_profile'] == 'AREA 0', 'wrong profile')
        require(set(recorded['rtl_sha256']) == {'flex_core.v', 'flex_loader.v', 'flex_top.v'}, 'incomplete RTL inventory')
        binding = verify()
        qualified = binding['source_sha256'] if stock_timing else binding['archived_hook_build']['source_sha256']
        require(receipt['source_sha256'] == qualified, 'identified source profile differs from qualification')
        for name, digest in recorded['rtl_sha256'].items():
            require(prep['inputs_sha256']['src/' + name] == digest, 'RTL differs from identified upload: ' + name)
        for name, digest in receipt['source_sha256'].items():
            require(prep['inputs_sha256'].get(name) == digest, 'profile input differs: ' + name)
        identity_extra = {'hardware_identity': recorded['identity'], 'identified_rtl_sha256': recorded['rtl_sha256']}
    require(prep['runtime'] == IMAGE and prep['upstream'] == PINS and prep['pdk'] == PDK, 'tool pins differ')
    container = container_identity(parent, prep)
    resolved = read(root / 'resolved.json')
    require(resolved['VERILOG_FILES'] == ['/project/src/' + n for n in
             ('flex_core.v', 'flex_loader.v', 'flex_top.v')], 'actual source list differs')
    require(resolved['FP_DEF_TEMPLATE'] == '/project/tt/tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def',
            'actual 8x4 DEF differs')
    require(resolved['STA_CORNERS'] == CORNERS and resolved['CLOCK_PERIOD'] == 25
            and resolved['DIE_AREA'] == [0, 0, 1724.16, 710.64], 'wrong constraints')
    checked = read(root / 'final/metrics.json')
    errors = metrics_checker.check_reports(checked, resolved)
    end = read(next(root.glob('*-misc-reportmanufacturability/state_out.json')))
    require(end['metrics'] == checked, 'final state metrics differ')
    sta, = root.glob('*-openroad-stapostpnr')
    timing_state = read(sta / 'state_in.json')
    for kind in ('nl', 'def', 'sdc', 'spef', 'odb'):
        require(timing_state[kind] == end[kind], kind + ' changed after STA')
    views = exports(parent)
    data = {name: sha(path) for name, path in views.items()}
    parasitic = root / 'final/spef/nom' / (TOP + '.nom.spef')
    data['spef'] = sha(parasitic)
    def equivalent(state_path, digest):
        host = parent / Path(state_path).relative_to('/out')
        require(sha(host) == digest, 'export differs from ' + state_path)
    for kind, key in [('nl', 'netlist'), ('gds', 'gds'), ('lef', 'lef'), ('sdc', 'sdc')]:
        equivalent(end[kind], data[key])
    equivalent(end['spef']['nom_*'], data['spef'])
    sdc_text = views['sdc'].read_text()
    if stock_timing:
        require(prep['variant'] == 'identified-edge' and not prep.get('sensor_output_eco') and not prep['fanout_eco'],
                'stock constraints must use the stock tools and identified source')
        require((resolved['PNR_SDC_FILE'], resolved['SIGNOFF_SDC_FILE']) ==
                ('/project/src/sensor_route.sdc', '/project/src/signoff.sdc'), 'wrong constraint profiles')
        sdc_text = signoff_from_route(sdc_text)
        identity_extra['stock_signoff_sdc_sha256'] = SIGNOFF_SHA
    constraints = prior.check_sdc(sdc_text)
    netlist = views['netlist'].read_text()
    if prep.get('sensor_output_eco'):
        identity_extra['sensor_output_repair'] = check_sensor_output_repair(netlist)
    corners = {}
    for corner in CORNERS:
        folder = sta / corner
        raw_log = (folder / 'sta.log').read_text()
        if stock_timing:
            for message in ("Reading design constraints file at '/project/src/signoff.sdc'",
                            "[INFO] Setting output delay to: 10.0", "[INFO] Setting input delay to: 10.0"):
                require(raw_log.count(message) == 1, 'missing or ambiguous stock signoff at ' + corner)
        raw = prior.fresh_metrics(raw_log)
        filtered = read(folder / 'filter_unannotated_metrics.json')
        for name in (*metrics_checker.CORNER_ZERO_COUNTS, *metrics_checker.CORNER_NONNEGATIVE_SLACKS):
            key = name + '__corner:' + corner
            values = filtered if name == 'timing__unannotated_net_filtered__count' else raw
            require(values[key] == checked[key], 'post-route metric mismatch: ' + key)
        coverage = prior.annotation_coverage((folder / 'checks.rpt').read_text(), netlist)
        require(not (folder / 'unpropagated.rpt').read_text().strip(), 'unpropagated clocks')
        require(not re.search(r'^.*\[(?:WARNING|ERROR) [^\]]+\].*$', raw_log, re.MULTILINE), 'STA warning')
        paths = {}
        for delay, name in [('max', 'setup'), ('min', 'hold')]:
            report = folder / (delay + '.rpt')
            path = critical(report)
            require('clock network delay (propagated)' in report.read_text(), 'clock not propagated')
            reference = checked['timing__' + name + '__ws__corner:' + corner]
            require(abs(reference - path['slack_ns']) < 0.000002, 'worst signed slack differs: ' + name)
            paths[name] = path
        exported_sdf, = (root / 'final/sdf').rglob('*' + corner + '*.sdf')
        equivalent(end['sdf'][corner], sha(exported_sdf))
        corners[corner] = {**paths, 'sdf_sha256': sha(exported_sdf),
                          'sdf_file': str(exported_sdf.relative_to(parent)), 'coverage': {
                             k: v for k, v in coverage.items() if k != 'unannotated_driver_names'}}
    lef_size = re.findall(r'^\s*SIZE ([0-9.]+) BY ([0-9.]+)\s*;', views['lef'].read_text(), re.MULTILINE)
    require(len(lef_size) == 1 and [float(v) for v in lef_size[0]] == [1724.16, 710.64], 'LEF size mismatch')
    return {'schema': 'buscraft-matched-8x4-audit-v1', 'status': 'failed' if errors else 'passed',
            'physical_metric_errors': errors, 'source': prep, **identity_extra,
            'runtime': container, 'resolved_sha256': sha(root / 'resolved.json'),
            'metrics_sha256': sha(root / 'final/metrics.json'), 'prepared_sha256': sha(parent / 'preparation.json'),
            'rc_corner': 'nom', 'checked_physical_metrics': 28, 'signoff_corners': corners,
            'constraints': constraints, 'setup_margin': prior.check_setup_margin('setup-margin-2ns', checked),
            'exports_sha256': data, 'stdcell_area_um2': checked['design__instance__area__stdcell'],
            'area_including_fill_um2': checked['design__instance__area'],
            'synthesis_cell_area_um2': read(next(root.glob('*-yosys-synthesis/state_out.json')))['metrics']['design__instance__area'],
            'cell_metrics': {k: v for k, v in checked.items() if k in ('design__instance__count', 'design__instance__utilization',
                             'design__core__area', 'design__die__area')},
            'area_variants': {k: v for k, v in checked.items() if k.startswith('design__instance__area__')},
            'signoff_log': str(sta.relative_to(parent)), 'functional_gate_or_sdf_replay_executed_by_audit': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.run.resolve())
    write(args.output, result)
    if result['status'] != 'passed':
        raise SystemExit('Final physical metrics failed: ' + str(result['physical_metric_errors']))


if __name__ == '__main__':
    main()
