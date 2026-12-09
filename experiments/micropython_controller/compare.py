# SPDX-License-Identifier: Apache-2.0
"""Compare audited runtime observations, retaining parser wording differences."""
import argparse,hashlib,json
from pathlib import Path
from experiments.micropython_controller.audit import audit

def compare(micro,cpy, *, micropython_binary=None):
    m,c=audit(micro,micropython_binary=micropython_binary),audit(cpy)
    assert (m['runtime'],c['runtime'])==('micropython','cpython')
    assert m['heap'] in ('128K','256K')
    keys=('rtl_revision','selected_core_sha256','clock_profile','cases','started_image_hashes','max31855_frames','max31855_bits','uart_frames_within_spi_frames','continuous_intervals','route_commits','route_entries_read_back','timer_wrap_event_elapsed_us','checkpoint_receipts_matched','frozen_rtl_hashes')
    assert all(m[k]==c[k] for k in keys)
    traces={}
    for name in ('pins','bus','events','outputs'):
        digest=lambda folder:hashlib.sha256((folder/(name+'.json')).read_bytes()).hexdigest()
        mh,ch=digest(micro),digest(cpy);assert mh==ch
        traces[name]=mh
    ms=json.loads((micro/'sources.json').read_text());cs=json.loads((cpy/'sources.json').read_text())
    assert ms==cs
    cases=[]; parser_errors=[]
    for folder in (micro,cpy):
        rows=json.loads((folder/'result.json').read_text())['report']['cases']
        malformed=next(r for r in rows if r['name']=='json_invalid_requests')['responses'][1]
        assert malformed['ok'] is False and isinstance(malformed['error'],str) and malformed['error']
        parser_errors.append(malformed['error'])
        malformed['error']='runtime-specific JSON parser diagnostic'
        cases.append(rows)
    assert cases[0]==cases[1]
    return dict(passed=True,micropython_run=str(micro),cpython_run=str(cpy),matching_source_files=len(ms),matching_public_trace_hashes=traces,matching_case_results=len(cases[0]),parser_errors=parser_errors,matching_observations={k:m[k] for k in keys},micropython_heap=m['heap'],planned_128k_full_matrix_passed=m['heap']=='128K',limit='Same explicitly modeled time and SDK-shaped facade. Does not compare physical interpreter/USB latency or prove RP2350 execution. Older failed runs remain failed.')
def main():
    p=argparse.ArgumentParser();p.add_argument('micropython',type=Path);p.add_argument('cpython',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--micropython-binary',type=Path,help='independent local VM binary for a new final-RTL run')
    a=p.parse_args()
    result=compare(a.micropython,a.cpython,micropython_binary=a.micropython_binary);a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
if __name__=='__main__':main()
