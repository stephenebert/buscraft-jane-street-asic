# SPDX-License-Identifier: Apache-2.0
"""Check decoded fields without importing transmitter code. Fail closed on unknown roles."""

from itertools import groupby
import re
from zlib import crc32


def sd_crc(x):
    # Divide the 40-bit command, extended with seven zeros, by x^7+x^3+1.
    remainder = (0x4800000100 | x) << 7
    for i in range(39, -1, -1):
        if remainder & (128 << i):
            remainder ^= 0x89 << i
    return remainder


def usb_bits(x):
    reg = 0xFFFF
    for i in range(8):
        feedback = (reg ^ (x >> i)) & 1
        reg = (reg >> 1) ^ (0xA001 * feedback)
    packet = bytes([128, 195, x]) + (reg ^ 65535).to_bytes(2, "little")
    return "".join(f"{b:08b}"[::-1] for b in packet)


def check(role, annotations, x, rows):
    """Return true only for the requested assignment and expected data."""
    if not annotations or any(r["decoder"] != role for r in annotations):
        return False
    v = [r["text"] for r in annotations]
    if any(re.search(r"\b(?:error|bad|invalid|incorrect|failed|warning)\b", t, re.I) for t in v):
        return False
    bits = "".join(t for t in v if t in ("0", "1"))
    upper, lower = f"{x:02X}", f"{x:02x}"

    def ordered(*texts):
        stream = iter(v)
        return all(t in stream for t in texts)

    if role == "pwm":
        return v.count(f"{20 + x % 61}.000000%") >= 3 and v.count("2.0 μs") >= 3
    if role == "dmx512":
        return (
            ordered(
                "Break",
                "MAB",
                "Start code",
                "0 / 0x0",
                "Channel 1",
                f"{x} / {x:#x}",
                "Channel 2",
                "90 / 0x5a",
            )
            and v.count("Stop bit") == 6
        )
    if role == "am230x":
        data = [t for t in v if t.startswith("Byte:")]
        if len(data) != 5 or not all(re.fullmatch(r"Byte: 0x[0-9a-f]{2}", t) for t in data):
            return False
        values = [int(t[-2:], 16) for t in data]
        return (
            ordered("Start", "Response", *data, "Checksum: OK", "End")
            and values[:2] == [1, x]
            and values[4] == sum(values[:4]) % 256
        )
    if role == "dali":
        return ordered("Startbit: 1", "Raw data: FE", "Raw data: " + upper, "BROADCAST")
    if role == "rgb_led_ws281x":
        return ordered("#12" + lower + "34", "RESET")
    if role == "st7735":
        return ordered("2C", upper, "00", "00", "RAMWR: Memory write")
    if role == "tlc5620":
        return ordered("DAC select: DACB", "Gain: x1", f"DAC value: {x}", "Falling edge on LOAD")
    if role == "microwire":
        data = "".join(t[-1] for t in v if t.startswith("SI bit: "))
        return v[0] == "Start bit" and data == "01" + f"{18:07b}{x:08b}"
    if role == "stepper_motor":
        # The decoder labels each step at the next edge. Check the final direction on pins.
        n = 3 + x % 8
        directions = [
            bool(b[3] & 2)
            for a, b in zip(rows, rows[1:])
            if b[4] & 3 == 3 and not (a[3] & 1) and b[3] & 1
        ]
        return directions == [True] * n + [False] * 2 and ordered(f"{n} steps", f"{n - 1} steps")
    if role == "avr_pdi":
        return v.count("Parity OK") == v.count("Stop bit") == 2 and v[-1] == "STCS ctrl 0x" + lower
    if role == "flexray":
        return ordered(
            "Header CRC: 0x51A (OK)", "Data byte 0: 0x" + lower, "Data byte 1: 0x00"
        ) and any(re.fullmatch(r"Frame CRC: 0x[0-9a-fA-F]+ \(OK\)", t) for t in v)
    if role == "i2s":
        return ordered("Left channel: 0000" + lower + "00", "Right channel: 00000000")
    if role == "ir_rc5":
        return ordered(
            "Startbit1: 1", "Startbit2: 1", "Togglebit: 0", "Address: 0 (TV receiver 1)"
        ) and v[-1].startswith(f"Command: {x % 64} (")
    if role == "ir_rc6":
        return any(
            a["text"] == "Toggle: 0" and a["end_ns"] - a["start_ns"] == 1777600 for a in annotations
        ) and ordered(
            "Synchronisation", "Startbit", "Field: 0", "Toggle: 0", "Address: 12", "Data: " + upper
        )
    if role == "ir_nec":
        return ordered(
            "Leader code",
            "Address: 0x12",
            "Address#: 0xED",
            "Command: 0x" + upper,
            f"Command#: 0x{255 - x:02X}",
            "Stop bit",
        )
    if role == "qi":
        return v.count("Parity bit") == 3 and ordered(f"Signal Strength: {x}", "Checksum OK")
    if role == "sda2506":
        return ordered("addr: 12", "CB: 00", "read: 12", "read", lower)
    if role == "sdcard_sd":
        return ordered(
            "Start bit",
            "Transmission: host",
            "Command: SEND_IF_COND (8)",
            "Argument: 0x000001" + lower,
            f"CRC: {sd_crc(x):#x}",
            "End bit",
        )
    if role == "usb_signalling":
        return (
            v[0] == "SOP"
            and v[-4:] == ["SE0", "SE0", "J", "EOP"]
            and bits == usb_bits(x)
            and v.count("Stuff bit: 0") == bits.count("111111")
        )
    if role == "rc_encode":
        return bits == f"{x:08b}1010" and v[-1] == "Sync"
    if role == "tdm_audio":
        return (
            v == (["Channel 1: " + lower + "00"] + [f"Channel {i}: 0000" for i in range(2, 9)]) * 2
        )
    if role == "cec":
        return ordered(
            "ST",
            "0x4f",
            "EOM=N",
            "ACK",
            "0x8a",
            "EOM=N",
            "ACK",
            "0x" + lower,
            "EOM=Y",
            "ACK",
            "4f:8a:" + lower,
        )
    if role == "maple_bus":
        return ordered(
            "Start pattern",
            "Size: 01",
            "SrcAP: 00",
            "DstAP: 20",
            "Cmd: 09",
            "Data: " + upper,
            *["Data: 00"] * 3,
            f"Cksum: {x ^ 0x28:02X}",
            "End pattern",
        )
    if role == "ook":
        return "".join(v) == f"111111110{x:08b}1T"
    if role == "usb_power_delivery":
        crc = crc32(bytes([0x6F, 0x11, x, 0, 0x34, 0x12]))
        return ordered("Preamble", "SOP", "[0]123400" + lower, f"CRC:{crc:08x}", "EOP")
    if role == "em4100":
        return (
            ordered(
                "Header",
                "Stop bit",
                *[f"Column parity {i}: OK" for i in range(1, 5)],
                "Tag: 5A5A5A5A" + upper,
            )
            and v.count("Row parity: OK") == 20
            and v.count("Tag: 5A5A5A5A" + upper) == 2
        )
    if role == "em4305":
        # Upstream displays the first byte in reversed bit order.
        first = int(f"{x:08b}"[::-1], 2)
        return ordered(
            "Write word",
            "Row parity OK",
            "Addr: 10",
            f"Data: {first:02X}",
            "Row parity OK",
            "Data: 7E",
            "Row parity OK",
            "Data: " + upper,
            "Row parity OK",
            "Data: 7E",
            "Row parity OK",
            "Column parity OK",
            "Stop bit",
        )
    if role == "swim":
        # The decoder labels parity positions. Check each command/data word here.
        if len(bits) != 61:
            return False
        for start, end in zip((0, 6, 17, 28, 39, 50), (6, 17, 28, 39, 50, 61)):
            word = bits[start:end]
            if word[0] != "0" or word[-1] != "1" or word[:-1].count("1") % 2:
                return False
        return (
            ordered(
                "synchronization frame",
                "write on-the-fly",
                "byte count 0x01",
                "address 0x000120",
                "0x" + lower,
                "ack",
                "0x" + lower,
            )
            and v.count("ack") == v.count("parity") == 6
        )
    if role == "ac97":
        fields = [r for r in annotations if r["text"] not in ("0", "1")]
        tags = [i for i, r in enumerate(fields) if re.fullmatch(r"[0-9a-f]{4}", r["text"])]
        if len(tags) != 2 or tags[0] != 0:
            return False
        for start, stop in zip(tags, [tags[1], len(fields)]):
            frame = fields[start:stop]
            if [r["text"] for r in frame[:4]] != ["9000", "READY: 1", "VALID: 200", "CODEC: 0"]:
                return False
            # sigrok labels a valid PCM slot twice over the same bit interval.
            # Count physical slots once. The tag above enables only slot 3.
            slots = [
                [r["text"] for r in group]
                for _, group in groupby(frame[4:], key=lambda r: (r["start_ns"], r["end_ns"]))
            ]
            if len(slots) != 12 or not all(
                re.fullmatch(r"[0-9a-f]{5}", word) for slot in slots for word in slot
            ):
                return False
            if any(int(word, 16) >> 12 != x for word in slots[2]):
                return False
        return True
    if role == "spdif":
        return ordered("Preamble B", f"Audio {x << 16:#x}", f"P: {x.bit_count() % 2}", "Preamble W")
    if role == "iec":
        return ordered(upper, "EOI")
    if role == "miller":
        return bits == f"0{x:08b}0"
    if role == "morse":
        return v[-2:] == [str(x % 10)] * 2
    if role == "dsi":
        return ordered("Startbit: 0", "Data: " + upper)
    if role == "t55xx":
        return ordered(
            "Start gap", "Write mode exit", "Opcode: 10", "Lock: 0", f"Data: {x:X}", "Addr: 3"
        )
    if role == "spi":
        return v[-2:] == [upper, upper]
    if role == "uart":
        return ordered("Start bit", upper, "Stop bit")
    if role == "ps2":
        return ordered("Start bit", "Data: " + upper, "Parity OK", "Stop bit")
    if role == "i2c":
        return ordered("Start", "Address write: 52", "ACK", "Data write: " + upper, "ACK", "Stop")
    if role == "wiegand":
        payload = f"{0x120000 + x:024b}"
        frame = str(payload[:12].count("1") % 2) + payload + str(1 - payload[12:].count("1") % 2)
        return bits == frame and v[-1] == "26 bits " + frame
    if role == "mdio":
        return ordered(
            "PRE #32",
            "ST (Clause 22)",
            "OP: WRITE",
            "PHYAD: 01",
            "REGAD: 04",
            "TA",
            "DATA: 00" + upper,
        )
    if role == "jtag":
        return ordered(
            "TEST-LOGIC-RESET",
            "CAPTURE-DR",
            "SHIFT-DR",
            f"DR TDI: {x:08b} ({x:#x}), 8 bits",
            "UPDATE-DR",
            "RUN-TEST/IDLE",
        )
    if role == "swd":
        samples = "".join(
            str(b[3] >> 1 & 1) for a, b in zip(rows, rows[1:]) if not (a[3] & 1) and b[3] & 1
        )
        return (
            ordered("W SELECT", "OK", f"0x{x:08x}")
            and samples[:8] == "10001101"
            and samples[13:46] == f"{x:032b}"[::-1] + str(x.bit_count() % 2)
        )
    if role == "can":
        # Polynomial division over SOF, ID, control and data. Exclude stuff bits.
        data = int(f"0{0x123:011b}0000001{x:08b}", 2) << 15
        for i in range(26, -1, -1):
            if data & (1 << (i + 15)):
                data ^= 0xC599 << i
        return ordered(
            "Start of frame",
            "Identifier: 291 (0x123)",
            "Data length code: 1",
            f"Data byte 0: {x:#x}",
            f"CRC-15 sequence: {data:#x}",
            "ACK slot: ACK",
            "End of frame",
        )
    if role == "onewire_link":
        return v == ["Reset", "Presence: true"] + ["Bit: " + bit for bit in f"{x:08b}"[::-1]]
    if role == "dcf77":
        return ordered(
            "CET: in effect",
            f"Minutes: {x}",
            "Minute parity: OK",
            "Hours: 14",
            "Hour parity: OK",
            "Day: 6",
            "Day of week: 7 (Sunday)",
            "Month: 12 (December)",
            "Year: 26",
            "Date parity: OK",
        )
    raise ValueError("no checker for " + role)
