# SPDX-License-Identifier: Apache-2.0
"""100 kHz TM1637 controller. It releases DIO during every ACK slot."""


def stimulus(seed: bytes) -> list[tuple[int, int, int]]:
    first, second = seed[1:3]
    if first == second:
        second ^= 1
    transfers = [(0x44,), (0xC0, first), (0x42,), (0xC0, second), (0xC0, first ^ 0xFF)]
    events = []

    def pins(ns, clk, dio):
        # UIO0 is driven. UIO1 is pulled up unless actively low.
        events.append((ns, 0xFC | (dio << 1) | clk, 1 if dio else 3))

    pins(0, 1, 1)
    t = 10_000
    for transfer in transfers:
        pins(t, 1, 0)  # START
        t += 5_000
        pins(t, 0, 0)
        for byte in transfer:
            for bit in range(8):
                value = (byte >> bit) & 1
                pins(t + 1_000, 0, value)
                pins(t + 5_000, 1, value)
                t += 10_000
                pins(t, 0, value)
            pins(t + 200, 0, 1)
            pins(t + 5_000, 1, 1)
            t += 10_000
            pins(t, 0, 1)
        pins(t + 1_000, 0, 0)
        pins(t + 5_000, 1, 0)
        pins(t + 10_000, 1, 1)  # STOP
        t += 20_000
    pins(t, 1, 1)
    return events
