# SPDX-License-Identifier: Apache-2.0
"""Check public pad samples without importing the assembler or simulator."""
import argparse
import csv
import json
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def capture(path):
    pads, enables = bytearray(), bytearray()
    with path.open() as f:
        rows = csv.reader(f)
        require(next(rows) == ["time_ps", "pads", "oe"], "wrong capture format")
        start = None
        for t, pins, oe in rows:
            if start is None:
                start = int(t)
            require(int(t) == start + 20_000 * len(pads), "missing or uneven samples")
            pads.append(int(pins, 16))
            enables.append(int(oe, 16))
    require(len(pads) == 60_550, "incomplete recording")
    require(set(enables) == {0x92, 0x9A}, "unexpected input or output enable")
    return pads, enables


def line(samples, bit):
    return bytes((s >> bit) & 1 for s in samples)


def pulses(signal, level=1):
    """Half-open intervals with an actual transition at each end."""
    require(signal[0] != level and signal[-1] != level, "truncated pulse")
    edges = [i for i in range(1, len(signal)) if signal[i] != signal[i - 1]]
    return list(zip(edges[::2], edges[1::2]))


def msb(signal, times):
    value = 0
    for i in times:
        value = value * 2 + signal[i]
    return value


def sensor(pads, stale):
    data = line(pads, 1)
    frames = []
    for rise, fall in pulses(line(pads, 0)):
        require(fall - rise == 125, "HX711 high phase")
        if not frames or rise - frames[-1][-1][1] > 125:
            frames.append([])
        require(not frames[-1] or rise - frames[-1][-1][1] == 125, "HX711 low phase")
        frames[-1].append((rise, fall))
    counts = list(map(len, frames))
    require(counts == [25, 25, 26, 26, 26, 25, 25], "HX711 clock counts")
    alarms = pulses(line(pads, 4))
    require(len(alarms) == int(stale), "alarm count")
    words = []
    for i, frame in enumerate(frames):
        require(data[frame[0][0] - 1] == 0, "HX711 data not ready")
        require(all(data[fall] for _, fall in frame[24:]), "HX711 tail not high")
        word = msb(data, [fall for _, fall in frame[:24]])
        selected_b = i > 0 and counts[i - 1] == 26
        expected = 0x61C387 if selected_b else 0x923456
        if stale and i == 3:
            require(selected_b and word == 0x923456, "missing stale B conversion")
            on, off = alarms[0]
            require(frame[23][1] <= on < frame[24][0] and
                    frame[24][1] <= off < frame[25][0], "misplaced alarm")
        else:
            require(word == expected, f"unexpected HX711 value on frame {i + 1}")
        words.append(f"{word:06x}")
    return words, alarms


def crc8(value):
    """Polynomial long division, independent of the firmware CRC instruction."""
    dividend = value << 8
    for shift in reversed(range(8)):
        if dividend & (0x100 << shift):
            dividend ^= 0x107 << shift
    return dividend


def spi(pads, enables, requests):
    mosi, miso = line(pads, 2), line(pads, 3)
    windows = pulses(line(pads, 6), level=0)
    drives = pulses(line(enables, 3))
    clocks = pulses(line(pads, 5))
    require(len(windows) == len(drives) == len(requests) == 14, "SPI transfer count")
    require(len(clocks) == 16 * len(requests), "SPI clock count")
    replies, samples = [], []
    for i, ((select, release), (drive, stop)) in enumerate(zip(windows, drives)):
        require(select <= drive < select + 25 and release <= stop <= release + 10,
                f"MISO drive window in transfer {i + 1}")
        burst = clocks[16*i:16*i + 16]
        require(release - select == 875, "SPI select width")
        for j, (rise, fall) in enumerate(burst):
            require(rise == select + 25 + 50*j + (50 if j >= 8 else 0)
                    and fall - rise == 25, "SPI clock spacing")
            require(miso[rise-1] == miso[rise] == miso[rise+1], "MISO at sample")
        rises = [t for t, _ in burst]
        request = msb(mosi, rises[:8])
        require(request == requests[i] and msb(mosi, rises[8:]) == 0, "SPI request")
        reply = msb(miso, rises[8:])
        require(reply == crc8(request), f"SPI CRC in transfer {i + 1}")
        replies.append(reply)
        samples.append(rises[8:])
    return replies, samples


def uart(pads):
    tx = line(pads, 7)
    require(tx[0] == tx[-1] == 1, "UART idle")
    frames = []
    pos = 0
    while True:
        start = tx.find(b"\x00", pos)
        if start == -1:
            break
        pos = start + 500
        require(pos <= len(tx), "truncated UART frame")
        bits = tx[start + 25:pos:50]
        require(bits[0] == 0 and bits[9] == 1, "UART framing")
        for j, bit in enumerate(bits):
            require(tx[start+50*j:start+50*(j+1)] == bytes([bit])*50, "UART bit width")
        frames.append((start, sum(bit << j for j, bit in enumerate(bits[1:9]))))
    require(len(frames) == 28, "UART frame count")
    return frames


def check_all(root):
    summary = {}
    for name in ("healthy", "stale", "wrong-address"):
        dest = root / name
        pads, enables = capture(dest / "pins.csv")
        requests = bytes.fromhex((dest / "requests.hex").read_text())
        if name == "healthy":
            baseline = pads, enables, requests
            require(len(set(requests)) == 14 and {0, 255} <= set(requests), "request variety")
        else:
            good_pads, good_enables, good_requests = baseline
            require(enables == good_enables and requests == good_requests, "different fixture")
            # Only sensor data and alarm may change for stale. Only TX for wrong-address.
            mask = 0xED if name == "stale" else 0x7F
            require(all(((a ^ b) & mask) == 0 for a, b in zip(pads, good_pads)),
                    f"{name} changed unrelated pins")
        words, alarms = sensor(pads, name == "stale")
        replies, sample_times = spi(pads, enables, requests)
        frames = uart(pads)
        mismatches = []
        overlaps = []
        for i, samples in enumerate(sample_times):
            (start, byte), (second, checksum) = frames[2*i:2*i+2]
            require(samples[0] - 100 < start <= samples[-1], "UART outside SPI response")
            require(start + 500 <= second <= start + 510, "missing UART byte pair")
            if (byte, checksum) != (requests[i], replies[i]):
                mismatches.append(i + 1)
            for on, off in alarms:
                overlaps.extend(t for t in samples if on <= t < off and start <= t < start + 500)
        if name == "wrong-address":
            require(all(v == 0 for _, v in frames) and len(mismatches) == 13,
                    "wrong-address control should produce only cleared bytes")
        else:
            require(not mismatches, f"UART data mismatch in transfers {mismatches}")
        if name == "stale":
            require(overlaps, "no SPI reply sampled during the alarm and UART frame")
        summary[name] = {
            "hx711_words": words, "alarm_intervals_cycles": alarms,
            "spi_requests": requests.hex(" "), "spi_crc": bytes(replies).hex(" "),
            "uart_bytes": bytes(v for _, v in frames).hex(" "),
            "uart_mismatched_pairs": mismatches,
            "spi_reply_samples_during_alarm_and_uart_cycles": overlaps,
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    print(json.dumps(check_all(parser.parse_args().captures), indent=2))
