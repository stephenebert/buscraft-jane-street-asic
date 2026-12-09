# SPDX-License-Identifier: Apache-2.0
"""New two-observed-edge requirements; earlier coalesced plan stays unchanged."""
import copy
from experiments.short_pulse_repair.plan import make_plan as prior


def make_plan():
    plan=copy.deepcopy(prior())
    plan['schema']='both-edge-repair-plan-v1'
    plan['variants']=['capture_fix','edge_snapshot']
    plan['scope']='Explicit scoped event metadata in pinned GPIO cdev V1/V2; same patched kernel and recompiled baseline/candidate modules.'
    plan['source_provenance']='source_variants and driver_source_sha256 identify historical inputs only. Both executed modules are local derivatives of complete_fix: prior capture_fix baseline and new edge_snapshot; both recompiled against the same newly patched kernel. Exact source, patches and binary hashes are frozen separately.'
    plan['measurement_fixture']['guest_change']='The inherited 1000-query broker/observer loop uses explicit V1 or V2 subscription variants, optional active-low flags, and an actual live value ioctl on the event descriptor after the horizon. The physical-output wrapper accepts either request ABI. The kernel fixture source is unchanged and rebuilt; kernel GPIO core and candidate driver are patched.'
    plan['device_configuration']['userspace_edge_request']='Per-case edge_request, abi and active_low fields; all preserve physical GPA0 change-mode configuration.'
    plan['not_established']=[item for item in plan['not_established'] if item!='A corrected short-pulse Linux driver']
    plan['not_established'].append('A general or upstream-accepted GPIO event fix beyond the explicit observed-snapshot contract')
    plan['prediction_policy']='Explicit predeclared notification counts, ordered labels and live-value checks apply equally to both variants. The 1500us both-edge two-record requirement is new; prior historical coalesced-case evidence and expectations remain unchanged.'
    plan['both_edge_contract']='New requirement: deliver each direction represented by cached-to-owned-capture-to-current samples, in per-pin order. No claim for transitions absent from those samples.'
    for spec in plan['cases']:
        expected=spec['expected']['capture_fix']
        if spec['edge_request']=='both': expected['notifications']=2
        spec['expected']={v:copy.deepcopy(expected) for v in plan['variants']}
        spec.update(abi='v1',active_low=False)
        if spec['output_mode']=='none' or spec['id']=='falling-persistent': ids=[]
        elif spec['edge_request']=='both':ids=[1,2]
        elif spec['edge_request']=='falling':ids=[2]
        else:ids=[1]
        spec['expected_event_ids']=ids
    for width in (1500,1800):
        case=copy.deepcopy(next(c for c in plan['cases'] if c['id']==f'both-{width}us'))
        case.update(id=f'v2-both-{width}us',abi='v2')
        plan['cases'].append(case)
    case=copy.deepcopy(next(c for c in plan['cases'] if c['id']=='both-1500us'))
    case.update(id='active-low-both-1500us',active_low=True,expected_event_ids=[2,1])
    plan['cases'].append(case)
    for spec in plan['cases']:
        spec['expected_live_value']=int(spec['output_mode']=='persistent') ^ int(spec['active_low'])
    plan['declared_boot_count']=len(plan['cases'])*2
    plan['limits']=[
        'INTCAP is one snapshot per bank, not an event FIFO; repeated unobserved transitions are not reconstructed.',
        'Capture direction is used only for the pin owning its INTF bit; unflagged completed pulses remain unresolved.',
        'A transition between GPIO snapshot and destructive terminal read-clear can still disappear.',
        'Independent live GPIO reads may clear pending hardware events; those reads remain live.',
        'Partial I2C-read failures publish no event metadata or partial cache update, but may already have cleared hardware capture.',
        'Per-pin observed order is retained; dispatch timestamps and pin iteration do not establish hardware timestamps or global order across pins.',
        'The existing cdev FIFO is bounded; overflow can lose events. No arbitrary-rate or arbitrary-width guarantee.',
        'Software debounce setup is unsupported for this pinned nested-IRQ MCP path; delayed debounce logic is unchanged and outside these tests.',
        'Functional RTL with ideal digital peripheral; no board, SDF, silicon or calibrated CPU/IPC timing claim.']
    return plan
