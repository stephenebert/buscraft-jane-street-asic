from pathlib import Path
import sys
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo))
from tools import protocol_program as p

def firmware(base):
    a = p.Assembler("flex-quad-wide-v1", instruction_set="word16-v1")
    a.emit(p.word_clear(), p.count(64))
    a.label("rotate")
    # The ISA uses immediate SRAM addresses. Move the data, not a pointer.
    for i in range(126):
        a.emit(p.data_load(base + i + 2), p.data_store(base + i))
    a.emit(p.word_read(), p.skip_ne(0))
    a.branch("jmp", "record")
    a.branch("jmp", "play")

    a.label("record")
    # MSB first on the wire. IN_BIT right puts that first bit at TX bit 0.
    for j in range(3):
        for _ in range(8):
            a.emit(p.wait_pin(0, 1), p.wait(5), p.in_bit(1, True), p.wait_pin(0, 0))
        if j == 0:
            a.emit(p.acc_load(0), p.acc_xor_rx())
        elif j == 1:
            a.emit(p.data_store(base + 126))  # A:B
        else:
            a.emit(p.data_store(base + 127))  # A:C, high byte ignored on replay
    a.emit(p.wait_pin(0, 1), p.wait_pin(0, 0))  # pulse 25
    a.branch("loop", "rotate")
    # Wait 20 us for the source to release DOUT. Then drive busy.
    a.emit(p.word_ones(), p.count(64), p.wait(999), p.out(2), p.direction(2))

    a.label("play")
    a.emit(p.data_load(base), p.tx_from_acc(), p.out(0))  # ready
    for j in range(3):
        if j == 1:
            a.emit(p.copy_rx())
        if j == 2:
            a.emit(p.data_load(base + 1), p.copy_rx())
        a.emit(*([p.edge_shift(0, 1, 1)] * 8))
    a.emit(p.load(1), p.edge_shift(0, 1, 1), p.wait_pin(0, 0))
    a.branch("loop", "rotate")
    a.label("end")
    a.branch("jmp", "end")
    return a.finish().words
