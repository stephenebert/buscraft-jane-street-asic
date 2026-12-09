# SPDX-License-Identifier: Apache-2.0
"""Independent flex public-pin decoder. No controller/Link/compiler imports."""
import hashlib


def commands(pins, acknowledged=True, *, max_read_selector=5):
    pending = {}; out = []
    for previous, current in zip(pins, pins[1:]):
        if not current['rst_n'] or not previous['rst_n']:
            pending.clear(); continue
        changed = ((previous['uo_out'] ^ current['uo_out']) & 1) if acknowledged else ((previous['ui_in'] ^ current['ui_in']) & 1)
        if not changed: continue
        fields=current['ui_in']; engine=(fields>>3)&1; transport=(fields>>1)&3; nibble=fields>>4
        if acknowledged:
            assert current['clk']==1 and previous['clk']==0
            assert current['uo_out']&1 == fields&1
        if transport==0: pending[engine]=[nibble,None]
        elif transport==1:
            assert engine in pending
            pending[engine][1]=nibble
        elif transport==2:
            assert engine in pending and pending[engine][1] is not None
            low,high=pending.pop(engine);out.append((engine,nibble,low|(high<<4)))
        else: assert 0 <= nibble <= max_read_selector, 'reserved public READ selector'
    return out


def uploaded_images(pins, acknowledged=True, *, max_read_selector=5):
    words={0:[],1:[]}; low={}; images=[]
    for engine,command,value in commands(pins,acknowledged,max_read_selector=max_read_selector):
        if (command,value)==(3,2):words[engine]=[];low.pop(engine,None)
        elif command==1:low[engine]=value
        elif command==2:
            assert engine in low
            words[engine].append(low.pop(engine)|(value<<8))
        elif (command,value)==(3,1):images.append((engine,words[engine][:]))
    return images


def routing_frames(pins, expected_engine=None, expected_mapping=None, expected_mask=None):
    """Model ownership/readback from public frames, including stopped peer release.

    A cross-bank selected commit must follow an accepted peer default-map commit
    with P1's reservation released, and four readbacks of that active descriptor.
    No controller receipt supplies the expected physical ownership.
    """
    def defaults():return {e:[8+e*4+p for p in range(4)] for e in (0,1)}
    active=defaults();shadow={e:list(v) for e,v in active.items()}
    pending={};low={};read_back={0:set(),1:set()};reads=commits=cross_bank=0
    commit_records=[]
    for before,row in zip(pins,pins[1:]):
        if not row['rst_n'] or not before['rst_n']:
            active=defaults();shadow={e:list(v) for e,v in active.items()}
            pending={};low={};read_back={0:set(),1:set()}
            continue
        if (before['uo_out']^row['uo_out'])&1:
            fields=row['ui_in'];engine=fields>>3&1;transport=fields>>1&3;nibble=fields>>4
            if transport==0:pending[engine]=[nibble,None]
            elif transport==1:pending[engine][1]=nibble
            elif transport==2:
                lo,hi=pending.pop(engine);value=lo|(hi<<4)
                if not row['uo_out']&128:
                    if nibble==1:low[engine]=value
                    elif nibble==3:
                        if value in (0,2):shadow[engine]=list(active[engine])
                        elif 0x10<=value<=0x13:shadow[engine][value-0x10]=low[engine]
                        elif value==0x14:
                            proposed={**active,engine:shadow[engine]}
                            claims=[v&7 for entries in proposed.values() for v in entries if v&8]
                            assert len(claims)==len(set(claims)), 'conflicting physical reservations accepted'
                            mapping=[v&7 for v in shadow[engine]]
                            mask=sum(((v>>3)&1)<<p for p,v in enumerate(shadow[engine]))
                            if engine==expected_engine and mapping==list(expected_mapping) and mask==expected_mask:
                                peer=1-engine
                                released=[peer*4+p+(8 if p!=1 else 0) for p in range(4)]
                                assert active[peer]==released, 'peer P1 reservation was not explicitly released'
                                assert read_back[peer]==set(range(4)), 'peer released routes were not read back before selected commit'
                                assert mapping[2]//4==peer, 'event did not cross the original bank boundary'
                                cross_bank+=1
                            active[engine]=list(shadow[engine]);read_back[engine]=set();commits+=1
                            commit_records.append(dict(engine=engine,pin_mapping=mapping,writable_mask=mask))
            elif 2<=nibble<=5:
                assert (row['uo_out']>>1)&15==active[engine][nibble-2], 'active route readback differs'
                read_back[engine].add(nibble-2);reads+=1
        owned={v&7 for entries in active.values() for v in entries if v&8}
        ownership_mask=sum(1<<pin for pin in owned)
        assert row['uio_oe']&~ownership_mask==0, 'physical drive outside active writable routes'
    assert commits>0 and reads>=4
    if expected_engine is not None:assert cross_bank>0, 'no validated cross-bank event configuration'
    return dict(route_commits=commits,route_entries_read_back=reads,
                cross_bank_configurations=cross_bank,route_commit_records=commit_records)


def audit(result,pins,calls):
    assert result['hardware_profile'] in ('flex-v2','flex-v3')
    routing=result['hardware_profile']=='flex-v3'
    engine=result['engine'];peer=1-engine
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if routing else tuple(engine*4+p for p in range(4))
    event_mask=1<<mapping[2]
    actual_injection=next(c['t_ps'] for c in calls if c['request'].get('kind')=='actual_ownership_wrong')
    released=next(c['t_ps'] for c in calls if c['request'].get('name')=='actual_ownership_released_without_global_reset')
    assert any(row['pico_oe']==8<<(engine*4) for row in pins if actual_injection<=row['t_ps']<=released)
    assert all(row['pico_oe']==0 or (actual_injection<=row['t_ps']<=released and row['pico_oe']==8<<(engine*4)) for row in pins)
    assert all(not row['pico_oe']&row['uio_oe'] for row in pins)
    assert all(row['uio_oe']==0 and row['uo_out']==0 for row in pins if not row['rst_n'])
    images=uploaded_images(pins)
    expected=[(engine,[0x307d]+[0]*124+[0xB004,0x1004,0x307f]),
                    (engine,[0xB004,0x1000,0x3002]),(peer,[0xB001,0x1001,0x3002]),(engine,[0x1000])]
    if routing:expected += [(engine,[0x3000]),(engine,[0xD000,0]),(peer,[0xB001,0x1001,0x3002]),(engine,[0xB00F,0x100F,0x3002])]
    assert images==expected,images
    reports={r['name']:r for r in result['report']}
    for entry in result['report']:
        if 'pins' in entry:
            p=entry['pins']; assert any(row['t_ps']<=p['t_ps'] and all(row[k]==p[k] for k in p if k!='t_ps') for row in pins)
    p=reports['128_words_high_pc_output_high']['pins'];assert p['uio_oe']==event_mask and p['uio_out']&(event_mask)
    p=reports['replacement_output_low']['pins'];assert p['uio_oe']==event_mask and not p['uio_out']&(event_mask)
    p=reports['fault_preserves_peer_without_global_reset']['pins'];assert p['rst_n']==1 and p['uio_oe']==1<<(4*peer) and p['uio_out']&(1<<(4*peer))
    for name in ('ack_timeout_invalidates_without_global_reset','ownership_refusal_without_global_reset'):
        assert reports[name]['pins']['rst_n']==1
    p=reports['actual_ownership_released_without_global_reset']['pins'];assert p['rst_n']==1 and p['pico_oe']==0
    p=reports['explicit_global_close']['pins'];assert p['rst_n']==0 and p['uio_oe']==0
    assert reports['wrong_profile_rejected_before_io']['cases']==4
    if routing:
        assert reports['invalid_routes_rejected_before_io']['cases']==5
        assert reports['route_state_and_conflict_controls']['states']==['running','paused']
        p=reports['input_only_permissions_preserve_running_peer']['pins']
        assert p['rst_n']==1 and p['uio_oe']==1<<(4*peer) and p['uio_out']&(1<<(4*peer))
    begin=next(i for i,c in enumerate(calls) if c['request'].get('kind')=='ack_stuck')
    end=next(i for i,c in enumerate(calls) if c['request'].get('name')=='ack_timeout_invalidates_without_global_reset')
    assert sum(c['request']['op']=='clock' and c['request'].get('value')==1 for c in calls[begin:end])==18
    return dict(status='passed',hardware_profile=result['hardware_profile'],engine=engine,
        **(routing_frames(pins,engine,mapping,15) if routing else {}),actual_acknowledged_commands=len(commands(pins)),loaded_images=[dict(engine=e,words=len(w)) for e,w in images],
        pin_rows=len(pins),rpc_calls=len(calls),controls=['wrong_profile_before_io','invalid_images_before_io','invalid_tail_fault',
        'peer_preserved_without_global_reset','stuck_ack','wrong_drive_ownership','actual_pico_drive_released'])
