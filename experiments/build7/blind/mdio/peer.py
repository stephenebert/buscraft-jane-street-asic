# SPDX-License-Identifier: Apache-2.0
"""Generate management station traffic. The host never drives read data."""


def stimulus(seed: bytes) -> list[tuple[int, int, int]]:
    a = int.from_bytes(seed[1:3], "big")
    b = int.from_bytes(seed[1:3], "little")
    if a == b:
        b ^= 1
    frames = []
    for i, value in enumerate((a, b, 0, 0xffff)):
        # Clause 22 sends both address fields and the word MSB first.
        frames.append("01" "01" "00001" "10000" "10" + f"{value:016b}")
        if i == 0:
            frames.append("01" "10" "00010" "10000" + "z" * 18)
        frames.append("01" "10" "00001" "10000" + "z" * 18)

    events = [(0, 0xfe, 1)]  # MDC low, MDIO pulled high.
    ns = 1200
    for frame in frames:
        for symbol in "1" * 32 + frame + "z":  # One idle clock between frames.
            low = 0xfc if symbol == "0" else 0xfe
            driven = 1 if symbol == "z" else 3
            events.extend([(ns, low, driven), (ns + 500, low | 1, driven)])
            ns += 1000
    events.extend([(ns, 0xfe, 1), (ns + 2000, 0xfe, 1)])
    return events
