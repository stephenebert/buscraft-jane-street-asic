#!/usr/bin/env python3
"""Generate programmable-I/O firmware for an 8-N-1 UART on P0.

This is a program generator, not a dedicated UART peripheral. Periods are in
core clocks. Initial DIR and final HALT use one word each; each frame uses nine.
"""

import argparse
from itertools import islice
from typing import Iterable, List

try:
    from tools.hardware_profile import PROFILES, profile as get_profile
    from tools.protocol_program import validate_words
except ModuleNotFoundError:  # Direct script execution.
    from hardware_profile import PROFILES, profile as get_profile
    from protocol_program import validate_words


def uart_program(payload: Iterable[int], period: int, profile="legacy-v1") -> List[int]:
    """Return words within the selected profile capacity; HALT releases P0."""
    capacity = get_profile(profile)["program_words"]
    maximum_bytes = (capacity - 2) // 9
    try:
        data = list(islice(payload, maximum_bytes + 1))
    except TypeError as error:
        raise ValueError("payload must be an iterable of bytes") from error
    if not isinstance(period, int) or isinstance(period, bool) or not 3 <= period <= 4097:
        raise ValueError("bit period must be an integer from 3 through 4097")
    if not 1 <= len(data) <= maximum_bytes:
        raise ValueError("payload must contain one through %d bytes" % maximum_bytes)
    if any(not isinstance(value, int) or isinstance(value, bool) or
           not 0 <= value <= 255 for value in data):
        raise ValueError("payload values must be bytes")
    words = [0xB001]                   # Enable P0; reset latch is UART idle high.
    for value in data:
        base = len(words)
        words.extend([
            0x4000 | value,             # LOAD byte
            0x6008,                    # COUNT eight data bits
            0x1000,                    # OUT start bit
            0x2000 | (period - 2),      # WAIT through the start bit
            0x5000,                    # SHIFT onto output pin zero
            0x2000 | (period - 3),
            0x7000 | (base + 4),        # LOOP over the data bits
            0x1001,                    # OUT stop bit
            0x2000 | (period - 2),
        ])
    return validate_words(words + [0x0000], profile)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", help="hexadecimal bytes, for example '48 65 6c 6c 6f'")
    parser.add_argument("--period", type=int, default=174, help="clocks per bit (default: 174)")
    parser.add_argument("--hardware-profile", choices=PROFILES, default="flex-sram-512")
    args = parser.parse_args()
    try:
        words = uart_program(bytes.fromhex(args.payload), args.period, args.hardware_profile)
    except ValueError as error:
        parser.error(str(error))
    for word in words:
        print("{:04x}".format(word))


if __name__ == "__main__":
    main()
