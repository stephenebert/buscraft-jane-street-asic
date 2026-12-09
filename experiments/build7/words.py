"""Public host, all four instruction memories, and all byte values at 50 MHz."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock
from experiments.identity_host.run import RTL
from diagnostic_host import WideLink, WIDE_IDENTITY, QUAD_IDENTITY
from tools import protocol_program as isa
from tools.hardware_profile import QUAD, WIDE
from tools.diagnostic_upload import upload_verified_program
from tools.sram_simulation import bind_fixture, sram_models

ROOT = Path(__file__).resolve().parents[2]
ISA = isa.WORD_INSTRUCTION_SET


def reference(crc, byte):
    # Shift input bits into the feedback tap separately.
    for i in range(8):
        feedback = (crc ^ (byte >> i)) & 1
        crc = (crc >> 1) ^ (0xA001 if feedback else 0)
    return crc


def image(index):
    asm = isa.Assembler(WIDE, instruction_set=ISA)
    expected = []

    def check(value):
        expected.append(value)
        asm.emit(isa.word_read(), isa.pause(), isa.rx_from_acc(), isa.pause())

    def pair(value):
        asm.emit(isa.acc_load(value & 255), isa.rx_from_acc(), isa.acc_load(value >> 8))

    asm.emit(isa.word_clear())
    check(0)
    pair(255)
    asm.emit(isa.word_load())
    pair(1)
    asm.emit(isa.word_add())
    check(256)
    asm.emit(isa.word_ones())
    pair(1)
    asm.emit(isa.word_add())
    check(0)
    asm.emit(isa.word_ones())
    for c in b'123456789':
        asm.emit(isa.acc_load(c), isa.rx_from_acc(), isa.word_crc16())
    check(0x4B37)
    crc = 0x4B37
    # Each engine continues from the check vector with a distinct byte stream.
    for c in range(index, 256, 4):
        asm.emit(isa.acc_load(c), isa.rx_from_acc(), isa.word_crc16())
        crc = reference(crc, c)
        check(crc)
    asm.emit(isa.halt())
    return asm.finish(), expected


def refuse(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("invalid image or target accepted")


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--cells", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    for code in range(0x4B06, 0x4C00):
        refuse(lambda: isa.validate_words([code, 0], WIDE, instruction_set=ISA))
    for code in range(0x4B00, 0x4B06):
        refuse(lambda: isa.validate_words([code, 0], QUAD, instruction_set=isa.SHARED_INSTRUCTION_SET))
    refuse(lambda: isa.Assembler(QUAD, instruction_set=ISA))
    wrong = Mock(hardware_profile=WIDE)
    wrong.identify.return_value = dict(QUAD_IDENTITY)
    refuse(lambda: upload_verified_program(wrong, image(0)[0], hardware_instruction_set=ISA))
    wrong.replace_verified.assert_not_called()
    bench, sources = bind_fixture(ROOT, ROOT/'test/sensor_service_bridge.v', args.out, WIDE)
    if args.netlist:
        sources = sram_models(ROOT) + [args.cells / 'sg13cmos5l_udp.v',
                   args.cells / 'sg13cmos5l_stdcell.v', args.netlist]
    binary = args.out / 'word.vvp'
    subprocess.run(['iverilog', '-g2012', '-DFUNCTIONAL', '-DSIM', '-s', 'sensor_service_bridge',
                    '-Psensor_service_bridge.PERIOD=20', '-o', binary, *sources, bench], check=True)
    rtl = RTL(shutil.which('vvp'), binary, args.out)
    results = []
    try:
        link = WideLink(lambda ui: rtl.call(0, ui), lambda: rtl.call(2)[0], lambda n: rtl.call(1, n))
        for index in (3, 0, 2, 1):
            engine = link.engine(index)
            assert engine.identify() == dict(WIDE_IDENTITY)
            program, expected = image(index)
            receipt = upload_verified_program(engine, program, hardware_instruction_set=ISA)
            assert receipt['transport_receipt']['slots_verified'] == 512
            engine.start()
            words = []
            for want in expected:
                got = 0
                for shift in (0, 8):
                    rtl.call(1, 48)
                    assert engine.status()['paused']
                    got |= engine.snapshot() << shift
                    engine.resume()
                assert got == want, (index, len(words), got, want)
                words.append(got)
            rtl.call(1, 20)
            assert engine.status()['done']
            results.append(dict(index=index, slots=512, length=len(program.words), results=words))
            print('PASS engine', index, len(program.words), 'words', len(words), 'comparisons', flush=True)
    finally:
        rtl.close()
    (args.out/'summary.json').write_text(json.dumps(dict(netlist=str(args.netlist) if args.netlist else None,
        clock_ns=20, engines=results, reserved_rejected=250, old_identity_rejected=True), indent=2)+'\n')


if __name__ == '__main__':
    main()
