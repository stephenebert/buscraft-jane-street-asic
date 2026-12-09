# SPDX-License-Identifier: Apache-2.0
"""Separate fresh-heap diagnostic; this does not qualify the 13-case matrix."""
import sys,json,socket,gc
ROOT=sys.argv[0].rsplit('/',3)[0]
sys.path.insert(0,ROOT+'/demo/asic-startup')
sys.path.insert(0,ROOT+'/demo/asic-bringup')
sys.path.insert(0,ROOT+'/experiments/micropython_controller')
from client import ContinuousBoard
from continuous import ContinuousLoader
from loader import SDK_REVISION
from facade import Remote

def run(remote):
    with open(sys.argv[2]) as stream:words=json.load(stream)['mcp_words']
    board=ContinuousBoard(remote)
    loader=ContinuousLoader(board,board.design,board.sleep_ms,board.sleep_us,board.ticks_us,
        lambda a,b:(a-b+(1<<29))%(1<<30)-(1<<29),
        board_identity='MicroPython fresh-heap diagnostic with RTL facade',sdk_revision=SDK_REVISION,
        exclusive_controls=True,compatible_board=True,hardware_profile='flex-v3',design_profile='flex-v3',
        engine=0,pin_mapping=(2,0,5,3),writable_mask=4)
    loader.select_engine(1,pin_mapping=(4,5,6,7),writable_mask=13);loader.configure_pins()
    loader.select_engine(0,pin_mapping=(2,0,5,3),writable_mask=4);loader.configure_pins()
    receipt=loader.replace(words);assert receipt['program_word_count']==64
    assert receipt['program_sha256']=='fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04'
    arm=loader.arm();remote.call('launch_bus',delay_us=1000)
    event=loader.monitor();assert event['event_seen'];final=loader.finish()
    gc.collect()
    remote.call('finish',report=dict(diagnostic='fresh128_single_trial',loaded=receipt,arm=arm,event=event,
        final=final,memory_after_gc=dict(allocated=gc.mem_alloc(),free=gc.mem_free()),
        qualification_128k_full_matrix=False))

sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
sock.connect(socket.getaddrinfo('127.0.0.1',int(sys.argv[1]),socket.AF_INET,socket.SOCK_STREAM)[0][-1])
try:run(Remote(sock.makefile('rwb',0)))
finally:sock.close()
