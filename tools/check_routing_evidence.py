#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-audit the retained pin-routing physical reports without external assets.

The original full run remains historical. This checks its recorded observations
and immutable copies, not a new physical-flow execution or silicon measurement.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_physical_reports import check_reports, CORNER_ZERO_COUNTS, CORNER_NONNEGATIVE_SLACKS

BASE = 'results/pin_routing_release_evidence'
MANIFEST_SHA = 'ed89d7ca0032fe587449e8ec323b625f9c9c1b3fbc03b88fcde8e49ead893ce4'
QUALIFICATION = 'results/pin_routing_evidence/physical_qualification.json'
QUALIFICATION_SHA = '2e71a7d75eaaf3d043d230d85daac361359e1462788c604deec864e072260e67'
CHECKS = ['KLayout pin label overlapping drawing', 'KLayout SG13CMOS5L DRC',
          'KLayout zero area', 'KLayout Checks', 'Pin check', 'Boundary check',
          'Layer check', 'Cell name check', 'Analog pin check']


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checked(root, name, expected=None):
    relative = Path(name)
    require(not relative.is_absolute() and '..' not in relative.parts, 'Unsafe evidence path')
    path = root / relative
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()),
            'Missing or linked evidence: ' + name)
    require(expected is None or sha(path) == expected, 'Evidence changed: ' + name)
    return path


def verify(root=ROOT):
    root = Path(root).resolve()
    manifest = json.loads(checked(root, BASE + '/manifest.json', MANIFEST_SHA).read_text())
    qualification = json.loads(checked(root, QUALIFICATION, QUALIFICATION_SHA).read_text())
    require(manifest['qualification_sha256'] == QUALIFICATION_SHA and qualification['status'] == 'passed'
            and qualification['strict_checks_passed'] == 28 and qualification['official_checks'] == CHECKS,
            'Incomplete retained physical qualification')
    raw = {}
    seen = set()
    for item in manifest['files']:
        require(item['copy'] not in seen, 'Duplicate retained file')
        seen.add(item['copy'])
        data = checked(root, item['copy'], item['sha256']).read_bytes()
        require(len(data) == item['bytes'], 'Retained length changed')
        if item.get('encoding') == 'gzip':
            data = gzip.decompress(data)
            require(len(data) == item['source_bytes'] and
                    hashlib.sha256(data).hexdigest() == item['source_sha256'], 'Compressed source changed')
        raw[item['copy'].removeprefix(BASE + '/')] = data
    def load(name):
        return json.loads(raw[name])
    metrics = load('physical/runs/candidate/final/metrics.json')
    resolved = load('physical/runs/candidate/resolved.json')
    errors = check_reports(metrics, resolved)
    require(not errors, 'Retained physical metrics fail: ' + '; '.join(errors))
    for corner in resolved['STA_CORNERS']:
        directory = 'physical/runs/candidate/57-openroad-stapostpnr/' + corner + '/'
        log = raw[directory + 'sta.log.gz'].decode()
        observed = dict((key, float(value)) for key, value in
                        re.findall(r'^%OL_METRIC_[IF] (\S+) (\S+)$', log, re.M))
        filtered = load(directory + 'filter_unannotated_metrics.json')
        for name in (*CORNER_ZERO_COUNTS, *CORNER_NONNEGATIVE_SLACKS):
            key = name + '__corner:' + corner
            source = filtered if name == 'timing__unannotated_net_filtered__count' else observed
            require(key in source and source[key] == metrics[key], 'Raw timing differs: ' + key)
        require(not raw[directory + 'unpropagated.rpt'].strip(), 'Unpropagated clocks')
    xml = ET.fromstring(raw['official/tools/precheck/reports/results.xml'])
    cases = xml.findall('.//testcase')
    require([case.get('name') for case in cases] == CHECKS and
            not any(xml.findall('.//' + name) for name in ('error', 'failure', 'skipped')),
            'Official layout checks failed, skipped or incomplete')
    log = raw['official/precheck.log'].decode()
    require('PreCheck DRC enabled: false' in log, 'Full DRC not selected')
    for rule in ['Cnt.c', 'Cnt.d', 'V1.c', 'V2.c', 'V3.c', 'TV1.c', 'TV1.d']:
        require(re.search(r'Executing rule ' + re.escape(rule) + r'\s*$', log, re.M),
                'Enclosure rule execution missing: ' + rule)
    require(load('physical/completion.json')['exit_code'] == 0 and
            load('physical/completion.json')['status'] == 'passed', 'Physical run did not complete')
    return dict(schema='routing-retained-evidence-v1', status='passed', hardware_profile='flex-v3',
                manifest_sha256=MANIFEST_SHA, qualification_sha256=QUALIFICATION_SHA,
                retained_files=len(raw), strict_checks=28, official_checks=CHECKS,
                exports=qualification['exports'], rtl_sha256=qualification['rtl_sha256'],
                physical_flow_rerun=False,
                scope='Retained raw reports and identities; nominal RC/three PVT corners, '
                      'GDS DRC, DEF/LEF-based LVS, no SDF or manufactured-silicon test.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.root), indent=2, sort_keys=True))
