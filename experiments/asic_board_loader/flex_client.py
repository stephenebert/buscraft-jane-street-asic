# SPDX-License-Identifier: Apache-2.0
"""Actual board loader, both banks, public-pin failures; no fabricated ACKs."""
import os
from loader import Loader, LoaderError, SDK_REVISION
from experiments.asic_board_loader.facade import Board


def run(remote):
    board=Board(remote); engine=int(os.environ['BOARD_ENGINE']); peer=1-engine
    profile=os.environ['BOARD_PROFILE']; routing=profile=='flex-v3'
    mapping=((2,0,5,3) if engine==0 else (6,4,1,7)) if routing else tuple(engine*4+p for p in range(4))
    declaration=dict(pin_mapping=mapping,writable_mask=15) if routing else {}
    event_mask=1<<mapping[2]
    report=[]
    def make():
        loader=Loader(board,board.design,board.sleep_ms,board_identity='SIMULATED two-engine facade',
            sdk_revision=SDK_REVISION,exclusive_controls=True,compatible_board=True,
            hardware_profile=profile,design_profile=profile,engine=engine,**declaration)
        if routing:
            default=loader.read_routes();assert default['mapping']==tuple(engine*4+p for p in range(4)) and default['writable_mask']==15
            # Release the peer's reset reservation on its logical P1 before
            # routing our P2 event across the original bank boundary.
            loader.select_engine(peer,pin_mapping=tuple(peer*4+p for p in range(4)),writable_mask=13)
            loader.configure_pins()
            released=loader.read_routes()
            assert released['mapping']==tuple(peer*4+p for p in range(4)) and released['writable_mask']==13
            loader.select_engine(engine,**declaration)
            loader.configure_pins()
            actual=loader.read_routes();assert actual['mapping']==mapping and actual['writable_mask']==15
        return loader
    def checkpoint(name):
        value=remote.call('checkpoint',name=name);report.append(dict(name=name,pins=value));return value
    before=remote.sequence
    for kwargs in (dict(hardware_profile='unknown'),dict(hardware_profile='flex-v2'),
                   dict(hardware_profile='legacy-v1',design_profile='flex-v2'),
                   dict(hardware_profile='flex-v2',design_profile='flex-v2',engine=2)):
        try: Loader(board,board.design,board.sleep_ms,board_identity='simulated',**kwargs)
        except LoaderError:pass
        else:raise AssertionError('wrong profile accepted')
    assert remote.sequence==before
    report.append(dict(name='wrong_profile_rejected_before_io',cases=4))
    if routing:
        before=remote.sequence
        invalid=[{},dict(pin_mapping=(0,1,2),writable_mask=15),dict(pin_mapping=(0,1,2,True),writable_mask=15),dict(pin_mapping=(0,0,2,3),writable_mask=3),dict(pin_mapping=(0,1,2,3),writable_mask=True)]
        for declaration_bad in invalid:
            try:Loader(board,board.design,board.sleep_ms,board_identity='simulated',hardware_profile=profile,design_profile=profile,**declaration_bad)
            except LoaderError:pass
            else:raise AssertionError('invalid routing declaration accepted')
        assert remote.sequence==before
        report.append(dict(name='invalid_routes_rejected_before_io',cases=len(invalid)))
    loader=make()
    # Full candidate capacity, with the output loop above the old PC limit.
    words=[0x3000|125]+[0]*124+[0xB004,0x1004,0x3000|127]
    loader.replace(words);loader.start();loader.step(8)
    p=checkpoint('128_words_high_pc_output_high')
    assert p['uio_oe']==event_mask and p['uio_out']&(event_mask)
    loader.replace([0xB004,0x1000,0x3002]);loader.start();loader.step(8)
    p=checkpoint('replacement_output_low');assert p['uio_oe']==event_mask and not p['uio_out']&(event_mask)
    loader.stop()
    if routing:assert loader.read_routes()['mapping']==mapping
    p=checkpoint('stop_releases_selected_pins');assert p['uio_oe']==0
    before=remote.sequence
    for words in ([],[0]*129,[0x10000],[True],[-1]):
        try:loader.replace(words)
        except LoaderError:pass
        else:raise AssertionError('invalid image accepted')
    assert remote.sequence==before
    report.append(dict(name='five_invalid_images_rejected_before_io'))
    # Peer remains executing across selected-engine stop, clear and fault.
    loader.select_engine(peer,**(dict(pin_mapping=tuple(peer*4+p for p in range(4)),writable_mask=13) if routing else {}));loader.replace([0xB001,0x1001,0x3002]);loader.start();loader.step(8)
    loader.select_engine(engine,**declaration);loader.replace([0x1000]);loader.start()
    try:loader.step(8)
    except LoaderError:pass
    else:raise AssertionError('unwritten tail did not fault')
    p=checkpoint('fault_preserves_peer_without_global_reset')
    assert p['rst_n']==1 and p['pico_oe']==0 and p['uio_oe']==1<<(peer*4)
    loader.close();p=checkpoint('explicit_global_close');assert p['rst_n']==0 and p['uio_oe']==0
    loader=make();remote.call('inject',kind='ack_stuck')
    try:loader.replace([0])
    except LoaderError as error:assert 'ACK timeout' in str(error)
    else:raise AssertionError('stuck ACK accepted')
    p=checkpoint('ack_timeout_invalidates_without_global_reset');assert p['rst_n']==1 and p['pico_oe']==0
    remote.call('inject',kind='none');loader.close()
    loader=make();remote.call('inject',kind='ownership_wrong')
    try:loader.start()
    except LoaderError as error:assert 'Pico drive mask' in str(error)
    else:raise AssertionError('wrong ownership accepted')
    p=checkpoint('ownership_refusal_without_global_reset');assert p['rst_n']==1
    remote.call('inject',kind='none');loader.close()
    loader=make();remote.call('inject',kind='actual_ownership_wrong')
    before=remote.call('checkpoint')
    assert before['pico_oe']==8<<(engine*4) and before['uio_oe']==0
    try:loader.start()
    except LoaderError as error:assert 'Pico drive mask' in str(error)
    else:raise AssertionError('actual wrong ownership accepted')
    p=checkpoint('actual_ownership_released_without_global_reset')
    assert p['rst_n']==1 and p['pico_oe']==0
    remote.call('inject',kind='none');loader.close()
    if routing:
        loader=make()
        # Only an explicit selected STOP may make running/paused code remappable.
        for state,words in [('running',[0x3000]),('paused',[0xD000,0])]:
            loader.replace(words);loader.start();loader.step(8)
            prior=loader._link.commands
            try:loader.configure_pins()
            except LoaderError as error:assert 'already-stopped' in str(error)
            else:raise AssertionError('active remap accepted')
            assert loader._link.commands==prior
            status=loader._link.engine(engine).status()
            assert status['running'] and status['paused']==(state=='paused')
            loader.stop();assert loader.read_routes()['mapping']==mapping
        loader.select_engine(peer,pin_mapping=tuple(peer*4+p for p in range(4)),writable_mask=13)
        loader.replace([0xB001,0x1001,0x3002]);loader.start();loader.step(8)
        loader.select_engine(engine,**declaration)
        try:loader.configure_pins((peer*4,)+mapping[1:],1)
        except LoaderError:pass
        else:raise AssertionError('peer ownership conflict accepted')
        assert loader.read_routes()['mapping']==mapping
        loader.stop()
        loader.configure_pins(mapping,0)
        loader.replace([0xB00F,0x100F,0x3002]);loader.start();loader.step(8)
        p=checkpoint('input_only_permissions_preserve_running_peer')
        assert p['rst_n']==1 and p['uio_oe']==1<<(peer*4) and p['uio_out']&(1<<(peer*4))
        loader.stop();assert loader.read_routes()['writable_mask']==0
        loader.close()
        # New startup resets routes to bank defaults, checked inside make().
        loader=make();loader.close()
        report.append(dict(name='route_state_and_conflict_controls',states=['running','paused'],conflict_preserves_routes=True,stop_retains_routes=True,reset_restores_defaults=True))
    remote.call('finish',report=report)
