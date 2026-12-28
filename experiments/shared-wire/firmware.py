"""Assemble before looking at any inputs. No chip serials or trace access."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'buscraft-jane-street-asic'))
from tools import protocol_program as p

def engine():
    return p.Assembler("flex-quad-wide-v1",instruction_set="word16-v1")

def command(a, name, reject):
    a.emit(p.count(8))
    a.label(name)
    a.emit(p.wait_pin(0,0),p.wait(749),p.in_bit(0,right=True),p.wait_pin(0,1))
    a.branch("loop",name)
    a.emit(p.skip_ne(0xf0))
    a.branch("jmp",name+"_ok")
    a.branch("jmp",reject)
    a.label(name+"_ok")

def listen():
    # Observe two valid Search ROM passes, not an arbitrary bus. In a
    # complete search, the master's 64 branch selections form one ROM.
    a=engine()
    for lane in range(2):
        a.emit(p.wait_pin(0,0),p.wait_pin(0,1),p.wait_pin(0,0),p.wait_pin(0,1))
        command(a,'cmd%d'%lane,'bad')
        for byte in range(8):
            tag='observe%d_%d'%(lane,byte)
            a.emit(p.count(8))
            a.label(tag)
            for _ in range(2):a.emit(p.wait_pin(0,0),p.wait_pin(0,1))
            a.emit(p.wait_pin(0,0),p.wait(749),p.in_bit(0,True),p.wait_pin(0,1))
            a.branch('loop',tag)
            a.emit(p.data_store(8*lane+byte))
    a.emit(p.halt())
    a.label('bad')
    a.emit(p.trap())
    return a.finish().words

def answer(lane):
    a=engine()
    a.emit(p.out(0))
    a.label('reset')
    # 100us of continuous low. Poll every 500ns even after dropping out.
    a.emit(p.wait_pin(0,0),p.count(200))
    a.label('qualify')
    a.emit(p.wait(22))
    a.branch('jpin','reset',0,1)
    a.branch('loop','qualify')
    a.emit(p.wait_pin(0,1),p.wait(1499),p.direction(1),p.wait(2999),p.wait(2999),p.direction(0),p.wait_pin(0,1))
    command(a,'cmd','reset')
    for byte in range(8):
        tag='b%d'%byte
        a.emit(p.data_load(8*lane+byte),p.count(8))
        a.label(tag)
        # First slot: pull down for zero. Second slot: pull down for one.
        for invert in (True,False):
            a.emit(p.copy_rx(),p.wait_pin(0,0),p.shift(0,enable=True,invert=invert),
                   p.wait(1499),p.direction(0),p.wait_pin(0,1))
        # Save x>>1 at a lane-private temporary. Isolate bit 0 using
        # x XOR ((x>>1)<<1), then compare that bit to the master's choice.
        a.emit(p.acc_load(0),p.acc_xor_rx(),p.crc_lsb(0),p.data_store(16+lane),
               p.crc_msb(0),p.acc_xor_rx(),p.rx_from_acc(),p.wait_pin(0,0),
               p.wait(749),p.skip_ne(0))
        a.branch('jmp',tag+'_zero')
        a.branch('jpin','reset',0,0)
        a.branch('jmp',tag+'_continue')
        a.label(tag+'_zero')
        a.branch('jpin','reset',0,1)
        a.label(tag+'_continue')
        a.emit(p.data_load(16+lane),p.rx_from_acc(),p.wait_pin(0,1))
        a.branch('loop',tag)
    a.branch('jmp','reset')
    return a.finish().words

def compile_images(out):
    out.mkdir(exist_ok=True)
    for name,fn in [('learn',listen),('left',lambda:answer(0)),('right',lambda:answer(1))]:
        words=fn()
        (out/(name+'.hex')).write_text(''.join('%04x\n'%w for w in words))
        print(name,len(words))

if __name__=='__main__':compile_images(ROOT/'images')
