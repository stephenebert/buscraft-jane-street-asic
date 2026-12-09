# SPDX-License-Identifier: Apache-2.0
"""Hold the controls stable across each selection. Never drive the SENT wire."""


def stimulus(seed: bytes) -> list:
    # UIO3 run, UIO2 flip checksum bit 0, UIO1 select B. UIO0 pulled high.
    # Changes inside the current message select the following message.
    return [(0, 0xF1, 0x0E),
            (10_000, 0xF9, 0x0E),     # A
            (350_000, 0xFF, 0x0E),    # B with a bad checksum
            (975_000, 0xFB, 0x0E),    # same B with correct checksum
            (1_550_000, 0xF1, 0x0E),  # end after this CRC and one delimiter
            (2_000_000, 0xF1, 0x0E)]
