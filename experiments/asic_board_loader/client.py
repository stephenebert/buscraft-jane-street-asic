# SPDX-License-Identifier: Apache-2.0
import json,os,socket,sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'demo/asic-bringup'),str(root/'demo/asic-startup')]
from loader import Loader,LoaderError,SDK_REVISION
from experiments.asic_board_loader.facade import Board,Remote
from experiments.asic_board_loader.flex_client import run as run_flex


def run(remote):
    board=Board(remote)
    def prepare():return Loader(board,board.design,board.sleep_ms,
        board_identity='DECLARED SIMULATED Tiny Tapeout API facade; no physical board',
        sdk_revision=SDK_REVISION,exclusive_controls=True,compatible_board=True,
        hardware_profile='legacy-v1',design_profile='legacy-v1')
    report=[]
    def checkpoint(name,expected=None):
        sample=remote.call('checkpoint',name=name)
        if expected is not None:
            assert sample['uio_out'] >> 4 & 4 == expected
            assert sample['uio_oe'] >> 4 == 4
        report.append(dict(name=name,pins=sample))
    # While reset is held, change only Pico ownership and sample the same pin.
    # Its output latch remains high until the fixture explicitly clears it.
    board.uio_oe_pico.value = 7
    board.uio_in.value = 1
    assert board.pins.uio0() == 1
    board.uio_oe_pico.value = 0
    assert board.pins.uio0() == 0, 'released UIO0 still high'
    board.uio_oe_pico.value = 7
    assert board.pins.uio0() == 1, 'reenabling Pico lost the UIO0 latch'
    board.uio_in.value = 0
    board.uio_oe_pico.value = 0
    report.append(dict(name='pico_release_and_redrive_latched_uio'))
    loader=prepare()
    # Exact 64-word acceptance, final short image removes the former tail.
    loader.replace([0xB004,0x1004,0x3002]+[0]*61);loader.start();loader.step(8)
    checkpoint('64_words_output_high',4)
    loader.replace([0xB004,0x1000,0x3002]);loader.start();loader.step(8)
    checkpoint('replacement_output_low',0)
    loader.stop();checkpoint('stop_releases_protocol_pins')
    assert board.uo_out.value==0
    # Raw reset pulse while no clock, as in the SDK default reset pattern.
    board.reset_project(True);board.sleep_ms(2);board.reset_project(False);board.sleep_ms(2)
    checkpoint('stopped_clock_reset_masks_outputs')
    loader=prepare();loader.replace([0xB004,0x1004,0x3002]);loader.start();loader.step(8)
    checkpoint('reset_reload_output_high',4)
    loader.stop()
    before=remote.sequence
    for words in ([],[0]*65,[0x10000],[True],[-1]):
        try:loader.replace(words)
        except LoaderError:pass
        else:raise AssertionError('invalid image accepted')
    assert remote.sequence==before
    report.append(dict(name='five_invalid_images_rejected_before_io'))
    # Real memory invalidation: replacement has no jump, so invalid PC1 faults.
    loader.replace([0x1000]);loader.start()
    try:loader.step(8)
    except LoaderError:pass
    else:raise AssertionError('unwritten instruction did not fault')
    checkpoint('short_image_invalid_tail_fault_cleanup')
    loader=prepare();remote.call('inject',kind='ack_stuck')
    try:loader.replace([0])
    except LoaderError as e:
        assert 'ACK timeout' in str(e);report.append(dict(name='ack_timeout_rejected',error=str(e)))
    else:raise AssertionError('stuck ACK accepted')
    checkpoint('ack_timeout_cleanup')
    remote.call('inject',kind='none');loader=prepare()
    remote.call('inject',kind='ownership_wrong')
    try:loader.start()
    except LoaderError as e:
        assert 'Pico drive mask' in str(e);report.append(dict(name='wrong_drive_ownership_rejected',error=str(e)))
    else:raise AssertionError('wrong ownership accepted')
    checkpoint('ownership_cleanup')
    remote.call('inject',kind='none');loader=prepare()
    board.shuttle.enabled=object()
    try:loader.start()
    except LoaderError as e:
        assert 'selected project changed' in str(e);report.append(dict(name='changed_project_rejected',error=str(e)))
    else:raise AssertionError('changed project accepted')
    checkpoint('changed_project_cleanup')
    remote.call('finish',report=report)

if __name__=='__main__':
    connection=socket.socket(socket.AF_UNIX);connection.connect(os.environ['BOARD_SOCKET'])
    try:
        remote=Remote(connection.makefile('rwb',buffering=0))
        (run_flex if os.environ.get('BOARD_PROFILE') in ('flex-v2','flex-v3') else run)(remote)
    finally:connection.close()
