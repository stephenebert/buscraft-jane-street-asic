"""Independent observer of full Linux/RTL execution, using public wire records.

Does not import the peripheral or controller implementation. The decoder checks
Linux transfer requests against bits actually observed on SDA/SCL, reconstructs
loader commands, and checks the event's position and userspace outcome.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re


def require(value,message):
    if not value:raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frames(rows):
    result=[]; current=None
    for a,b in zip(rows,rows[1:]):
        start=a['scl']==b['scl']==1 and a['sda']==1 and b['sda']==0
        stop=a['scl']==b['scl']==1 and a['sda']==0 and b['sda']==1
        if start or stop:
            if current is not None:
                pulses=current['pulses']
                if len(pulses)%9==1:
                    trailer=pulses.pop()
                    require('fall' not in trailer,'closed incomplete byte at frame boundary')
                require(pulses and len(pulses)%9==0,'incomplete bytes on wire')
                require(all('fall' in p for p in pulses),'missing data falling edge')
                values=[];acks=[]
                for i in range(0,len(pulses),9):
                    values.append(sum(pulses[i+j]['sda'] << (7-j) for j in range(8)))
                    acks.append(pulses[i+8]['sda'])
                current.update(end=b['t_ps'],bytes=values,acks=acks,end_kind='restart' if start else 'stop')
                result.append(current)
            else:require(start,'STOP without START')
            current={'begin':b['t_ps'],'pulses':[]} if start else None
        elif current is not None and a['scl']==0 and b['scl']==1:
            require(a['sda']==b['sda'],'SDA transition on sampling edge')
            current['pulses'].append({'rise':b['t_ps'],'sda':b['sda']})
        elif current is not None and a['scl']==1 and b['scl']==0 and current['pulses']:
            require('fall' not in current['pulses'][-1],'two falls without rise')
            current['pulses'][-1]['fall']=b['t_ps']
    require(current is None,'unfinished transfer')
    return result


def interface(observations):
    """Observer-owned interface constants, not imported from host code."""
    name = observations.get('hardware_profile', 'legacy-v1')
    engine = observations.get('engine', 0)
    require(name in ('legacy-v1', 'flex-v2', 'flex-v3'), 'unknown observed hardware profile')
    require(type(engine) is int and engine in ((0, 1) if name != 'legacy-v1' else (0,)),
            'invalid observed engine')
    if name == 'flex-v3':
        require(observations.get('pin_mapping') == [engine*4+2,engine*4,5-engine*4,engine*4+3] and observations.get('writable_mask') == 4, 'missing or incorrect nondefault fixture routes')
    mapping=tuple(observations['pin_mapping']) if name=='flex-v3' else tuple((engine*4 if name!='legacy-v1' else 4)+p for p in range(4))
    return dict(name=name, engine=engine, mapping=mapping,
                writable_mask=observations['writable_mask'] if name=='flex-v3' else 15, shift=engine * 4 if name != 'legacy-v1' else 4,
                words=128 if name != 'legacy-v1' else 64,
                running=32 if name != 'legacy-v1' else 16,
                terminal=64 if name != 'legacy-v1' else 32,
                error=128 if name != 'legacy-v1' else 192)


def host_value(row, hardware):
    return row['ui_in'] if hardware['name'] != 'legacy-v1' else row['uio_in'] & 15


def flex_loader(rows, engine, routing=False):
    """Reconstruct the three-frame transport from public UI/UO only.

    Deliberately shares no assembler, host callback or hardware-profile table.
    Require field setup/hold and exactly one consumed low/high byte per command.
    """
    request = 0; pending = None; commands = []; memory = {}; address = 0
    readbacks=[]; peer_commands=[]
    low_engine = None
    low_nibble = high_nibble = low_byte = None; previous_fields = None; fields_since = 0
    for row in rows:
        fields = row['ui_in'] & 254
        if fields != previous_fields:
            previous_fields = fields; fields_since = row['t_ps']
        if not row['rst_n']:
            request = row['ui_in'] & 1
            require(request == 0, 'candidate REQ not idle during reset')
            continue
        req = row['ui_in'] & 1
        if pending is not None:
            require(fields == pending[1], 'candidate fields changed before ACK')
        if req != request:
            require(pending is None, 'candidate request before previous ACK')
            require(row['t_ps'] - fields_since >= 50000, 'candidate fields lack full-clock setup')
            require(routing or (fields >> 3) & 1 == engine, 'candidate command selected different engine')
            pending = (req, fields, row['t_ps']); request = req
        if pending is not None and row['uo_out'] & 1 == pending[0]:
            require(not row['uo_out'] & 128, 'candidate error at ACK')
            _, fields, begin = pending
            transport = (fields >> 1) & 3; nibble = fields >> 4
            if transport == 0:
                require(low_nibble is None and high_nibble is None, 'unconsumed candidate byte')
                low_nibble = nibble; low_engine=(fields>>3)&1
            elif transport == 1:
                require(low_nibble is not None and high_nibble is None and low_engine==(fields>>3)&1, 'candidate high nibble lacks same-engine low')
                high_nibble = nibble
            elif transport == 2:
                require(low_nibble is not None and high_nibble is not None and nibble < 4 and low_engine==(fields>>3)&1,
                        'candidate command lacks complete byte or has invalid opcode')
                value = low_nibble | high_nibble << 4
                low_nibble = high_nibble = None
                command = nibble
                if (fields>>3)&1 != engine:
                    peer_commands.append((command,value))
                    pending=None
                    continue
                commands.append((command, value, begin, row['t_ps']))
                if command == 0: address = value
                elif command == 1: low_byte = value
                elif command == 2:
                    require(low_byte is not None and 0 <= address < 128, 'invalid candidate word')
                    memory[address] = low_byte | value << 8; address += 1; low_byte = None
                elif command == 3 and value == 2: memory = {}; address = 0; low_byte = None
            else:
                require(routing and nibble in range(2,6), 'unexpected readback frame')
                readbacks.append(((fields>>3)&1,nibble,(row['uo_out']>>1)&15))
            pending = None
    require(pending is None and low_nibble is high_nibble is None, 'incomplete candidate transport')
    require(commands and commands[-1][:2] == (3, 1), 'last candidate command is not START')
    expected_controls=[(3,2),(3,1)]
    if routing:
        mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3]
        nibbles=[p|(8 if logical==2 else 0) for logical,p in enumerate(mapping)]
        prefix=[]
        for logical,value in enumerate(nibbles):prefix.extend([(1,value),(3,0x10+logical)])
        prefix.append((3,0x14))
        require([c[:2] for c in commands[:len(prefix)]] == prefix, 'incorrect staged route commands')
        peer=1-engine
        peer_nibbles=[peer*4+p|(8 if p!=1 else 0) for p in range(4)]
        peer_prefix=[(3,0)]
        for logical,value in enumerate(peer_nibbles):peer_prefix.extend([(1,value),(3,0x10+logical)])
        peer_prefix.append((3,0x14))
        require(peer_commands==peer_prefix,'peer release commands differ or peer was started')
        expected_readbacks=[(peer,p,v) for p,v in zip(range(2,6),peer_nibbles)]+[(engine,p,v) for p,v in zip(range(2,6),nibbles)]
        require(readbacks==expected_readbacks, 'active route readback missing or wrong')
        expected_controls=[(3,p) for p in range(0x10,0x15)]+expected_controls
    require([c[:2] for c in commands if c[0] == 3] == expected_controls, 'unexpected candidate control commands')
    require(sorted(memory) == list(range(len(memory))), 'noncontiguous candidate image')
    return [memory[i] for i in range(len(memory))], commands[-1][3]


def loader(rows, hardware_profile='legacy-v1', engine=0):
    hardware = interface(dict(hardware_profile=hardware_profile, engine=engine, **(dict(pin_mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3],writable_mask=4) if hardware_profile=='flex-v3' else {})))
    if hardware['name'] != 'legacy-v1':
        return flex_loader(rows, engine, hardware_profile=='flex-v3')
    pending=None; commands=[]; request=0; memory={};address=0;low=None
    for row in rows:
        if not row['rst_n']:
            request=row['uio_in']&1;continue
        req=row['uio_in']&1
        if req!=request:
            require(pending is None,'loader request before previous ACK')
            pending=(req,(row['uio_in']>>1)&3,row['ui_in'],row['t_ps'])
            request=req
        if pending is not None and ((row['uio_out']>>3)&1)==pending[0]:
            req,command,value,t=pending
            require(not row['uo_out']&128,'loader error at ACK')
            require(row['ui_in']==value,'loader value changed before ACK')
            commands.append((command,value,t,row['t_ps']))
            if command==0:address=value
            elif command==1:low=value
            elif command==2:
                require(low is not None and 0<=address<64,'invalid public-loader word')
                memory[address]=low|(value<<8);address+=1;low=None
            pending=None
    require(pending is None,'unacknowledged loader request')
    require(commands and commands[-1][:2]==(3,1),'last loader command is not START')
    require([c[:2] for c in commands if c[0]==3]==[(3,2),(3,1)],'unexpected control commands')
    require(sorted(memory)==list(range(len(memory))),'noncontiguous loaded image')
    return [memory[i] for i in range(len(memory))],commands[-1][3]


def check_device_effects(rows,decoded):
    """Reconstruct this one-input device contract from wire bytes alone.

    Register state is derived from real configuration writes. Neither the
    peer's read/clear log nor its internal final state supplies the answer.
    Read-clear occurs at the eighth data-bit fall, as declared for this model.
    """
    actions=[];pointer=None
    for frame in decoded:
        reading=bool(frame['bytes'][0]&1)
        if not reading:
            require(len(frame['bytes'])>=2,'missing register pointer')
            pointer=frame['bytes'][1]
            for offset,value in enumerate(frame['bytes'][2:]):
                actions.append((frame['pulses'][(offset+2)*9+7]['fall'],0,'write',pointer+offset,value))
        else:
            require(pointer is not None,'read without register pointer')
            for offset,value in enumerate(frame['bytes'][1:]):
                address=(pointer+offset)%0x16
                pulses=frame['pulses'][(offset+1)*9:(offset+2)*9]
                actions.append((pulses[0]['rise'],2,'read',address,value))
                if address in (16,17,18,19):
                    actions.append((pulses[7]['fall'],3,'clear',address,0))
    for a,b in zip(rows,rows[1:]):
        if a['gpa0']!=b['gpa0']:
            actions.append((b['t_ps'],1,'input',0,b['gpa0']))
    actions.sort()
    registers=[0]*22;registers[0]=registers[1]=255
    external=pending=capture=baseline=0;index=0
    for row in rows:
        while index<len(actions) and actions[index][0]<=row['t_ps']:
            time,_,kind,address,value=actions[index];index+=1
            if kind=='write':
                require(0<=address<22,'unsupported wire register write')
                registers[address]=value
                if address in (10,11):
                    require(not value&0xa2,'unsupported configuration mode')
                    registers[10]=registers[11]=value
            elif kind=='input':
                require(value==1 and external==0,'not a single persistent rising input')
                external=value
                require(registers[4]==1 and registers[5]==0 and registers[8]==registers[9]==0,
                        'input without declared interrupt configuration')
                require(registers[0]&1,'event pin configured as output')
                pending=1;capture=external^(registers[2]&1)
            elif kind=='read':
                if address==14:expected=pending
                elif address==15:expected=0
                elif address==16:expected=capture
                elif address==17:expected=0
                elif address==18:expected=external^(registers[2]&1)
                elif address==19:expected=0
                else:expected=registers[address]
                require(value==expected,'wire register reply violates independent device contract')
            elif kind=='clear' and address in (16,18):
                pending=0;baseline=external
        require(row['irq_n']==int(not pending),'wire IRQ does not follow input/read-clear contract')
    require(index==len(actions),'unconsumed device observations')


def audit_observations(obs,variant,condition,console):
    require(obs['finished'] and obs['failure'] is None,'incomplete RTL bridge')
    require(obs['condition']==condition,'condition mismatch')
    hardware=interface(obs); shift=hardware['shift']
    mapping=hardware['mapping']
    rows=obs['pin_rows'];require(len(rows)>100,'missing pin evidence')
    require(all(b['t_ps']>a['t_ps'] for a,b in zip(rows,rows[1:])),'nonmonotonic pin timestamps')
    for row in rows:
        require(row['sda']==((row['uio_in']>>mapping[0])&1) and row['scl']==((row['uio_in']>>mapping[1])&1),'pin aliases disagree')
        require(row['gpa0']==((row['uio_in']>>mapping[2])&1) and row['irq_n']==((row['uio_in']>>mapping[3])&1),'event/IRQ aliases disagree')
        require(not row['uio_oe'] & sum(1<<mapping[p] for p in (0,1,3)),'ASIC drove bus or IRQ')
        require(row['scl']==((row['controller_drive']>>1)&1),'clock altered by target')
        require(row['sda']==(row['controller_drive']&1)&int(not row['peer_sda_low']),'SDA resolution inconsistent')
        require(row['irq_n']==int(not row['peer_irq_low']),'IRQ resolution inconsistent')
        if row['uio_oe']&(1<<mapping[2]):
            require(row['gpa0']==((row['uio_out']>>mapping[2])&1),'GPIO was not actual ASIC output')
        if row['armed']:
            require(row['rst_n']==row['ena']==1,'reset or disable after arming')
            require(not row['uo_out']&hardware['error'],'armed engine fault/error')
            require(row['uo_out'] & hardware['running'] and not row['uo_out'] & hardware['terminal'], 'armed engine stopped or paused')
            if hardware['name'] != 'legacy-v1':
                require((row['ui_in'] >> 3) & 1 == hardware['engine'], 'armed status selected wrong engine')
        if hardware['name'] != 'legacy-v1':
            allowed=sum(1<<physical for logical,physical in enumerate(mapping) if hardware['writable_mask']&(1<<logical)) if hardware['name']=='flex-v3' else 15<<shift
            require(not row['uio_oe'] & ~allowed, 'ASIC drove outside declared physical output ownership')
    image,last_ack=loader(rows,hardware['name'],hardware['engine'])
    require(image==obs['program_words'],'loaded firmware differs from recorded firmware')
    require(hashlib.sha256(b''.join(v.to_bytes(2,'big') for v in image)).hexdigest()==obs['program_sha256'],'firmware hash mismatch')
    require(last_ack<=obs['arm_completed_ps'],'host commands after arming')
    held=[(r['ui_in'],host_value(r,hardware)) for r in rows if r['t_ps']>=obs['arm_completed_ps']]
    require(len(set(held))==1,'host interface changed during autonomous operation')
    decoded=frames(rows)
    for frame in decoded:
        for pulse in frame['pulses']:
            require(pulse['fall']-pulse['rise']==5_000_000,'bus high period differs from declared100kHz clock')
    check_device_effects(rows,decoded)
    requests=[x['payload'] for x in obs['rpc'] if x['direction']=='request']
    replies=[x['payload'] for x in obs['rpc'] if x['direction']=='reply']
    require(len(requests)==len(replies),'missing RPC reply')
    require([x['id'] for x in requests]==list(range(1,len(requests)+1)),'RPC sequence mismatch')
    require([x['id'] for x in requests]==[x['id'] for x in replies],'RPC IDs differ')
    serial_requests=[json.loads(x.split('LI_REQUEST ',1)[1]) for x in console.splitlines() if x.startswith('LI_REQUEST ')]
    serial_replies=[json.loads(x.split('LI_RESPONSE ',1)[1]) for x in console.splitlines() if x.startswith('LI_RESPONSE ')]
    require(serial_requests==requests and serial_replies==replies,'guest and host RPC ledgers disagree')
    xfers=[(a,b) for a,b in zip(requests,replies) if a['op']=='xfer']
    require(len(xfers)==len(obs['transfers']),'transfer list differs from requests')
    f_index=0; reads=[]; writes=[]; configured={}; arm_transfer_count=None
    for request in requests:
        if request['op']=='arm':
            arm_transfer_count=sum(1 for r in requests if r['id']<request['id'] and r['op']=='xfer')
    require(arm_transfer_count is not None,'missing arm')
    for i,((request,reply),transfer) in enumerate(zip(xfers,obs['transfers'])):
        require(request['msgs']==transfer['messages'],'request payload mutated')
        require(reply['status']==len(request['msgs']),'I2C transfer did not complete')
        require(reply['data']==transfer['sampled_bytes'],'response differs from sampled data')
        pointer=None
        for j,msg in enumerate(request['msgs']):
            require(f_index<len(decoded),'missing wire frame')
            frame=decoded[f_index];f_index+=1
            require(transfer['begin_ps']<=frame['begin']<frame['end']<=transfer['end_ps'],'frame outside transfer')
            reading=bool(msg['flags']&1)
            payload=reply['data'][j] if reading else msg['data']
            require(frame['bytes']==[(msg['addr']<<1)|int(reading)]+payload,'wire bytes differ from Linux transaction')
            expected_acks=([0]+[0]*(len(payload)-1)+[1]) if reading else [0]*(len(payload)+1)
            require(frame['acks']==expected_acks,'ACK/NACK differs from complete transfer')
            require(frame['end_kind']==('stop' if j==len(request['msgs'])-1 else 'restart'),'wrong transfer termination')
            if not reading:
                pointer=payload[0]
                if len(payload)>1:
                    writes.append({'pointer':pointer,'data':payload[1:],'transfer':i+1})
                    if i<arm_transfer_count:
                        for offset,value in enumerate(payload[1:]):configured[pointer+offset]=value
            elif pointer is not None:
                reads.append({'pointer':pointer,'data':payload,'frame':frame,'transfer':i+1})
    require(f_index==len(decoded),'unrequested wire frames')
    require(configured.get(0)==255 and configured.get(4)==1 and configured.get(5)==0 and configured.get(8)==0,
            'actual Linux configuration does not enable GPA0 change interrupt')
    transitions=[b['t_ps'] for a,b in zip(rows,rows[1:]) if not a['gpa0'] and b['gpa0']]
    require(len(transitions)==(0 if condition=='none' else 1),'wrong number of input edges')
    if condition=='late':
        require(len(image)==64,'late trigger does not use current64-word program')
        candidates=[r for r in reads if r['pointer']==14 and r['transfer']>arm_transfer_count]
        require(candidates,'no interrupt-status read')
        first=candidates[0]
        require(first['data']==[0,0],'late first interrupt status was not zero')
        pulses=first['frame']['pulses']
        selected=pulses[9+9+2]
        require(selected['fall']<transitions[0]<pulses[9+9+3]['rise'],'input not in selected INTFB bit interval')
    elif condition=='before':
        require(transitions[0]<next(r['frame']['begin'] for r in reads if r['transfer']>arm_transfer_count),'early event not before service')
    summary=obs['guest_summary']
    serial=[json.loads(line.split('LI_SUMMARY ',1)[1]) for line in console.splitlines() if line.startswith('LI_SUMMARY ')]
    require(serial==[summary],'userspace serial summary does not match broker')
    require('LI_COMPLETE' in console and 'reboot: Power down' in console,'guest did not finish and shut down')
    require('LI_ERROR' not in console,'guest infrastructure error')
    require(summary['probe_ok']==1 and summary['protocol_errors']==0,'probe or transport failed')
    require(summary['shared_services']==1 and summary['parent_irqs']>=1,'shared IRQ fixture did not dispatch')
    count=1 if condition=='before' or (condition=='late' and variant=='complete_fix') else 0
    require(summary['notifications']==count,'wrong userspace notification count')
    require(summary['event_ids']==(2 if count else 0),'wrong event edge type')
    require(sum(line.startswith('LI_EVENT ') for line in console.splitlines())==count,'event log/count mismatch')
    blocked=variant=='race_fix' and condition in ('none','late')
    require(summary['post_read_done']==int(not blocked),'driver mutex progress differs')
    if blocked:
        # The separately verified object disassembly binds +0x28 to the return
        # address of mutex_lock. This kernel unwinder omits that callee frame.
        require('LI_POST_READ_BLOCKED' in console and 'mcp23s08_get+0x28/0x80' in console and 'State:\tD (disk sleep)' in console,
                'timeout lacks real blocked driver mutex stack')
        require(len(xfers)==summary['fixture_xfers'],'blocked mutex unexpectedly reached postcheck transport')
    else:require('LI_POST_READ result=0' in console,'ordinary GPIO read did not complete')
    expected_pending=int(variant=='race_fix' and condition=='late')
    require(summary['irq_level']==expected_pending,'wrong pre-postcheck pending IRQ')
    if condition=='late' and variant=='complete_fix':
        require(summary['parent_irqs']>=2,'late repaired event lacked kernel redispatch')
    primary_reads=[{'pointer':r['pointer'],'data':r['data']} for r in reads
                   if arm_transfer_count<r['transfer']<=summary['fixture_xfers']]
    require(primary_reads,'no real handler register reads')
    return dict(variant=variant,condition=condition,hardware_profile=hardware['name'],engine=hardware['engine'],notifications=count,mutex_read_completed=not blocked,
                parent_irqs=summary['parent_irqs'],pending_irq=summary['irq_level'],
                configuration_transfers=arm_transfer_count,handler_reads=primary_reads,
                observed_frames=len(decoded),public_pin_rows=len(rows),actual_loaded_words=len(image),
                event_time_ps=transitions[0] if transitions else None)


def audit(directory):
    directory=Path(directory)
    results=[]
    manifest=json.loads((directory/'source-manifest.json').read_text())
    for name,expected in manifest.items():
        require(digest(directory/'sources'/name)==expected,'source snapshot mismatch: '+name)
    suite=json.loads((directory/'execution-summary.json').read_text())
    require(suite['status']=='executed' and suite['sources_unchanged'],'incomplete/mutated execution')
    for execution in suite['cases']:
        case=directory/(execution['variant']+'-'+execution['condition'])
        require(execution['simulator_passed'] and execution['qemu_exit']==execution['simulator_exit']==0,
                'failed kernel or simulator')
        require(digest(case/'initramfs.cpio.gz')==execution['initramfs_sha256'],'initramfs identity mismatch')
        require(digest(case/'rootfs/kernel_fixture.ko')==execution['fixture_sha256'],'fixture identity mismatch')
        require(digest(case/'rootfs/guest')==execution['guest_sha256'],'guest identity mismatch')
        obs=json.loads((case/'wire/observations.json').read_text())
        require(interface(obs) == interface(execution) == interface(suite), 'hardware profile or engine receipt mismatch')
        required_rtl = ('src/flex_top.v','src/flex_loader.v','src/flex_core.v') if interface(obs)['name']=='flex-v3' else ('experiments/flexibility/rtl/flex_top.v', 'experiments/flexibility/rtl/flex_loader.v', 'experiments/flexibility/rtl/flex_core.v') if interface(obs)['name']=='flex-v2' else ('src/project.v','src/programmable_output.v')
        require(all(p in manifest for p in required_rtl), 'selected RTL absent from source binding')
        result=audit_observations(obs,execution['variant'],execution['condition'],(case/'console.log').read_text())
        result['evidence_sha256']={name:digest(case/name) for name in ['console.log','wire/observations.json','execution.json']}
        results.append(result)
    declared={(v,c) for v in ['old','race_fix','complete_fix'] for c in ['none','before','late']}
    require(len(results)==9 and {(x['variant'],x['condition']) for x in results}==declared,'nine-case matrix incomplete or duplicated')
    return {'schema':'full-linux-rtl-audit-v1','status':'passed','hardware_profile':interface(suite)['name'],'engine':interface(suite)['engine'],'cases':results,
            'scope':'Complete Linux driver and real IRQ/userspace execution coupled to actual RTL; ideal virtual peripheral and explicitly decoupled time.',
            'not_established':['physical Linux board','manufactured silicon','calibrated timing across guest and chip','all traffic or schedules','human preference']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();require(not args.output.exists(),'output already exists')
    try:report=audit(args.directory)
    except Exception as error:
        report={'schema':'full-linux-rtl-audit-v1','status':'failed','error':str(error)}
        args.output.write_text(json.dumps(report,indent=2)+'\n');raise
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'status':report['status'],'cases':len(report['cases'])}))
