# SPDX-License-Identifier: Apache-2.0
"""Declare entry assumptions here. No measured times enter path selection."""
from examples.build7.buses import lin, smbus
from examples.sram512 import sd_spi
from experiments.build7.can_transceiver.firmware import transmitter
from experiments.build7.census.pxx1.firmware import assemble
from experiments.build7.i2c_fast.firmware import combined
from experiments.build7.packets.usb.firmware import build
from experiments.build7.spi_modes.firmware import program
from experiments.build7.usb_device import endpoint, transmit

from .analyze import interval, require
from .evidence import OUT, ROOT, word_hash


def images():
    def load(path):
        return [int(s, 16) for s in path.read_text().split()]

    return {
        "hx": load(ROOT / "experiments/build6/bench/alternating.hex"),
        **{f"spi{mode}": program(mode) for mode in range(4)},
        "crc": load(OUT / "spi-target.hex"),
        "uart": load(OUT / "uart-rx.hex"),
        "i2c": combined(adaptive=True),
        "can": transmitter().words,
        "lin": lin.assemble().words,
        "smbus": smbus.assemble().words,
        "sd": sd_spi.assemble().words,
        "usb": build(),
        "pxx": assemble(),
        "device": transmit.build(endpoint.REPLIES),
    }


def spi_clocks(words):
    # Keep each phase separate to correlate each pair of adjacent edges.
    gaps, periods = set(), set()
    end = words.index(0xF007)
    for phase in range(4):
        _, times = interval(words, 5, end, count=8, phase=phase)
        clocks = sorted(t for s, (t, latest) in times.items()
                        if words[s.pc] in (0xF002, 0xF006) and t == latest)
        require(len(clocks) == 64, "expected 32 full SPI clocks")
        for i in range(0, 62, 2):
            (gaps if i % 16 == 14 else periods).add(clocks[i + 2] - clocks[i])
    return sorted(periods), sorted(gaps)


def pxx_complete(words):
    # SENT is zeroed at word 335. It is incremented once after each group
    # of eight shifts. The 18th match takes the closing flag path.
    require(words[333:336] == [0x4400, 0x4A00, 0x4E16] and
            words[380:387] == [0x4C16, 0x4401, 0x4600, 0x4A00, 0x4E16, 0xA012, 0x31AC]
            and words[352:354] == [0xF000, 0x5003], "PXX byte counter")
    require([pc for pc, w in enumerate(words) if w == 0x4E16] == [335, 384],
            "unexpected SENT write")

    def segment(a, b, count, expected, **kw):
        span, times = interval(words, a, b, count=count, **kw)
        require({s.count for s in times if s.pc == b} == {expected}, "PXX loop count")
        return span

    lead = segment(95, 353, 1, 8, matched=True)
    middle = [segment(353, 352, n, n - 1) for n in range(8, 1, -1)]
    byte = segment(353, 352, 1, 8, predicates={385: True})
    tail = segment(353, 441, 1, 0, predicates={385: False})
    # Re-enter at SHIFT, a clock after each nonterminal falling edge.
    # Forget SRAM phase between pieces and allow a stuffed bit every time.
    return [lead[i] + 18 * sum(r[i] + 1 for r in middle) + 17 * (byte[i] + 1) + tail[i]
            for i in range(2)]


def static(programs):
    rows = {}

    def window(key, image, start, end, kind, assumption, **kw):
        span, _ = interval(programs[image], start, end, **kw)
        rows[key] = dict(image=image, pc=[start, end], kind=kind, entry=assumption,
                         assumptions=kw, cycles=list(span))
        return rows[key]

    for pc in (6, 11, 16, 20):
        require(programs["hx"][pc] == 0x810C, "edge opcode")
        window(f"hx{pc}", "hx", pc, pc, "edge", "P0 rising, TX prepared, P1 enabled",
               matched=True, armed=True)
    for mode in range(4):
        key = f"spi{mode}"
        words = programs[key]
        row = window(key, key, 5, words.index(0xF007), "width",
                     "CS assertion through release, first COUNT already executed", count=8)
        row["within_byte_cycles"], row["interbyte_cycles"] = spi_clocks(words)
    for pc in (69, 75):
        words = programs["crc"]
        # A high SCLK loops to the CS test immediately preceding the poll.
        require(words[pc - 1] == words[pc + 1] == 0xC1C0 and
                words[pc] == (0xC380 | ((pc - 1) & 63)) and words[pc + 2] == 0x5001,
                "CRC poll recurrence")
        row = window(f"crc{pc}", "crc", pc, pc + 2, "reply",
                     "Polling already active, SCLK fell, CS stays low",
                     predicates={pc: False, pc + 1: False})
        row["poll_extra_cycles"] = 1  # two single-clock JPINs
    window("i2c", "i2c", 10, 21, "width", "First SCL fall to fall, high by JPIN",
           predicates={17: True})
    window("stretch", "i2c", 99, 103, "reply", "Stretch wait already entered, SCL released",
           matched=True)
    for pc in (9, 164):
        require(programs["can"][pc:pc + 6:5] == [0x1000, 0x1001], "ACK pulse")
        window(f"can{pc}", "can", pc, pc + 5, "width", "TXD dominant ACK to release")
    for pid, pc, decisions in [(0x92, 41, {33: False}), (0x61, 88, {33: True, 35: False})]:
        window(f"lin{pid:02x}", "lin", 22, pc, "reply", "PID start to response, valid framing",
               matched=True, predicates={24: True, 31: True, **decisions})
    window("smbus", "smbus", 101, 104, "reply",
           "Read-address ACK falling SCL to first reply drive", matched=True)
    window("sd", "sd", 192, 195, "reply", "CMD8 R7, eighth padding fall to first data",
           matched=True, count=1)
    window("usb", "usb", 6, 13, "reply", "Final input strobe fall to first SYNC",
           matched=True, count=1)
    window("usb_end", "usb", 6, 386, "reply", "Final input strobe fall to start of EOP",
           matched=True, count=1)
    window("pxx", "pxx", 95, 337, "reply", "128th falling input strobe to first flag",
           matched=True, count=1)
    rows["pxx_end"] = dict(image="pxx", pc=[95, 441], kind="reply",
                           entry="Same strobe to last flag rise, exclusive SRAM, 18 bytes",
                           cycles=pxx_complete(programs["pxx"]))
    for i, pc in enumerate(j for j, w in enumerate(programs["device"]) if w == 0xB007):
        window(f"device{i}", "device", 2, pc, "reply",
               f"GO high to D+ enable, reply index {i} stable in word zero", matched=True,
               predicates={4 + 2 * j: i != j for j in range(i + 1)})
    for pc in range(5, 22, 2):
        window(f"uart{pc}", "uart", 3, pc, "sample",
               "Qualified start low to synchronized data or stop sample", matched=True)
    return dict(images={k: dict(words=len(w), sha256=word_hash(w)) for k, w in programs.items()},
                windows=rows)
