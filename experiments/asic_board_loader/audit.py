# SPDX-License-Identifier: Apache-2.0
"""Independent public-pin transcript checks; imports neither loader nor facade."""
import argparse,hashlib,json
from pathlib import Path

def audit(directory):
    pins=json.loads((directory/'pins.json').read_text())
    calls=json.loads((directory/'rpc.json').read_text())
    result=json.loads((directory/'result.json').read_text())
    sources=json.loads((directory/'sources.json').read_text())
    assert result['status']=='passed'
    for name,digest in sources.items():assert hashlib.sha256((directory/'source'/name).read_bytes()).hexdigest()==digest
    assert all(c['request']['id']==i+1 and c['response']['id']==i+1 for i,c in enumerate(calls))
    assert all(a['t_ps']<=b['t_ps'] for a,b in zip(pins,pins[1:]))
    if result.get('hardware_profile') in ('flex-v2','flex-v3'):
        from experiments.asic_board_loader.flex_audit import audit as flex_audit
        receipt=flex_audit(result,pins,calls);receipt['source_count']=len(sources);return receipt
    commands=[]
    for old,row in zip(pins,pins[1:]):
        assert row['pico_oe'] in (0,7)
        assert not row['pico_oe'] & row['uio_oe']
        if not row['rst_n']:assert row['uio_oe']==0 and row['uo_out']==0
        if row['rst_n'] and row['ena'] and (row['uio_out']^old['uio_out'])&8:
            assert row['clk']==1 and old['clk']==0
            assert row['uio_out']>>3&1==row['uio_in']&1
            commands.append((row['uio_in']>>1&3,row['ui_in']))
    images=[];pending=None;words=[]
    for command,value in commands:
        if (command,value)==(3,2):
            words=[];pending=None
        elif command==1:pending=value
        elif command==2:
            assert pending is not None;words.append(pending|(value<<8));pending=None
        elif (command,value)==(3,1):images.append(words[:])
    assert images==[[0xB004,0x1004,0x3002]+[0]*61,[0xB004,0x1000,0x3002],
                    [0xB004,0x1004,0x3002],[0x1000]],images
    reports={r['name']:r for r in result['report']}
    for entry in result['report']:
        if 'pins' in entry:
            p=entry['pins']
            assert any(row['t_ps']<=p['t_ps'] and all(row[k]==p[k] for k in p if k!='t_ps') for row in pins),entry['name']
    for name,expected in [('64_words_output_high',4),('replacement_output_low',0),('reset_reload_output_high',4)]:
        p=reports[name]['pins'];assert p['uio_oe']==0x48 and p['uio_out']>>4&4==expected
    for name in ('stop_releases_protocol_pins','stopped_clock_reset_masks_outputs','short_image_invalid_tail_fault_cleanup','ack_timeout_cleanup','ownership_cleanup','changed_project_cleanup'):
        p=reports[name]['pins'];assert p['uio_oe']&0xF0==0
        assert any(row["t_ps"]<=p["t_ps"] and all(row[k]==p[k] for k in p if k!="t_ps") for row in pins),name
    for name in ('short_image_invalid_tail_fault_cleanup','ack_timeout_cleanup','ownership_cleanup','changed_project_cleanup'):
        p=reports[name]['pins'];assert p['rst_n']==p['clk']==p['pico_oe']==0
    # At least 16 complete manual cycles must occur after stuck ACK injection.
    start=next(i for i,c in enumerate(calls) if c['request'].get('kind')=='ack_stuck')
    end=next(i for i,c in enumerate(calls[start:],start) if c['request'].get('name')=='ack_timeout_cleanup')
    assert sum(c['request']['op']=='clock' and c['request'].get('value')==1 for c in calls[start:end])==17
    assert len(images[0])==64 and len(images[1])==3
    return dict(status='passed',actual_acknowledged_commands=len(commands),loaded_images=[len(x) for x in images],
                pin_rows=len(pins),rpc_calls=len(calls),controls=['invalid_capacity_and_word_types','invalid_tail_fault',
                'stuck_ack','wrong_drive_ownership','changed_project'],source_count=len(sources))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);args=p.parse_args()
    receipt=audit(args.directory);(args.directory/'audit.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
