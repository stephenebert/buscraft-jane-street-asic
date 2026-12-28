"""One input, one open drain driver, one static DS18B20 per engine."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from tools import protocol_program as p

ROMS = [bytes.fromhex(s) for s in ["28 ee 94 f7 27 16 01 8d", "28 ee 87 54 25 16 02 33"]]


def check(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ (0x8C if c & 1 else 0)
    return c


def answer(lane, temp16):
    rom = ROMS[lane]
    assert check(rom) == 0
    data = temp16.to_bytes(2, "little", signed=True) + bytes([35, 5, 127, 255, 12, 16])
    scratch = data + bytes([check(data)])
    tmp = lane
    flag = lane + 2
    a = p.Assembler("flex-quad-wide-v1", instruction_set="word16-v1")

    def recv(tag):
        a.emit(p.count(8))
        a.label(tag)
        a.emit(p.wait_pin(0, 0), p.wait(749), p.in_bit(0, right=True), p.wait_pin(0, 1))
        a.branch("loop", tag)

    def case(byte, tag):
        a.emit(p.skip_ne(byte))
        a.branch("jmp", tag)

    def sendbit(inv=True):
        a.emit(
            p.wait_pin(0, 0),
            p.shift(0, enable=True, invert=inv),
            p.wait(1499),
            p.direction(0),
            p.wait_pin(0, 1),
        )

    a.emit(p.out(0), p.acc_load(0), p.rx_from_acc(), p.data_store(flag))
    a.label("reset")
    a.emit(p.wait_pin(0, 0), p.count(200))
    a.label("qualify")
    a.emit(p.wait(22))
    a.branch("jpin", "reset", 0, 1)
    a.branch("loop", "qualify")
    a.emit(
        p.wait_pin(0, 1),
        p.wait(1499),
        p.direction(1),
        p.wait(2999),
        p.wait(2999),
        p.direction(0),
        p.wait_pin(0, 1),
    )
    recv("romcmd")
    for b, tag in [(0xF0, "search"), (0xEC, "alarm"), (0xCC, "selected"), (0x55, "match")]:
        case(b, tag)
    a.branch("jmp", "reset")
    a.label("match")
    for i, x in enumerate(rom):
        recv("r%d" % i)
        case(x, "ok%d" % i)
        a.branch("jmp", "reset")
        a.label("ok%d" % i)
    a.label("selected")
    recv("devicecmd")
    case(0x44, "convert")
    case(0xBE, "read")
    # Read Power Supply (b4) sees a released wire, externally powered.
    # Other commands out of scope also release the line.
    a.branch("jmp", "reset")
    a.label("convert")
    # Static temperature, no conversion latency. Update alarm latch on Convert T.
    a.emit(
        p.acc_load(int(temp16 // 16 <= 5 or temp16 // 16 >= 35)),
        p.rx_from_acc(),
        p.data_store(flag),
    )
    a.branch("jmp", "reset")
    a.label("read")
    for i, x in enumerate(scratch):
        tag = "scratch%d" % i
        a.emit(p.load(x), p.count(8))
        a.label(tag)
        sendbit()
        a.branch("loop", tag)
    a.branch("jmp", "reset")
    a.label("alarm")
    a.emit(p.data_load(flag))
    case(1, "search")
    a.branch("jmp", "reset")
    a.label("search")
    for byte, x in enumerate(rom):
        tag = "b%d" % byte
        a.emit(p.acc_load(x), p.rx_from_acc(), p.count(8))
        a.label(tag)
        for inv in (True, False):
            a.emit(p.copy_rx())
            sendbit(inv)
        a.emit(
            p.acc_load(0),
            p.acc_xor_rx(),
            p.crc_lsb(0),
            p.data_store(tmp),
            p.crc_msb(0),
            p.acc_xor_rx(),
            p.rx_from_acc(),
            p.wait_pin(0, 0),
            p.wait(749),
            p.skip_ne(0),
        )
        a.branch("jmp", tag + "_zero")
        a.branch("jpin", "reset", 0, 0)
        a.branch("jmp", tag + "_continue")
        a.label(tag + "_zero")
        a.branch("jpin", "reset", 0, 1)
        a.label(tag + "_continue")
        a.emit(p.data_load(tmp), p.rx_from_acc(), p.wait_pin(0, 1))
        a.branch("loop", tag)
    a.branch("jmp", "reset")
    return a.finish().words


if __name__ == "__main__":
    (ROOT / "images").mkdir(exist_ok=True)
    for name, lane, t in [
        ("left", 0, 336),
        ("right", 1, 544),
        ("zero", 0, 0),
        ("near", 1, 545),
    ]:
        words = answer(lane, t)
        print(name, len(words))
        (ROOT / "images" / (name + ".hex")).write_text("".join("%04x\n" % w for w in words))
