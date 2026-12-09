"""Two full-byte SPI echo programs for the bounded digital timing experiment.

This does not change the existing SPI target or its documented minimum phase
width of 12 core clocks. The experiment tests a tighter, explicit contract:
MISO is stable for one core period before and after each response rising edge.
It does not require output updates to wait for falling edges. The early-reply
variant trades some hold time for setup time under that same contract.
"""

from tools.protocol_program import Program, loop, shift, spi_target_program, wait_pin


def spi_timing_program(variant="baseline", watchdog=256, profile="legacy-v1"):
    """Return Program(words, labels), with the original generator as baseline.

    P0/P1/P2/P3 are MOSI/MISO/SCLK/CS. Receive one byte, then echo all eight
    bits under the same CS assertion. The caller supplies external timing.
    Both variants currently occupy 22 words. Neither claims tolerance of
    analog metastability, arbitrary jitter, independent pin skew or early CS.

    baseline: WAIT SCLK low; SHIFT MISO; WAIT SCLK high; LOOP.
    early_reply: SHIFT MISO; WAIT SCLK low; WAIT SCLK high; LOOP.

    The latter prepares the following reply bit after the previous rising
    edge has been observed. Waiting low before the next high prevents reuse
    of that same observed high level. The first bit is prepared after full
    reception, COPY-reverse and COUNT, so it still depends on the command.
    """
    if variant not in ("baseline", "early_reply"):
        raise ValueError("variant must be baseline or early_reply")
    words = spi_target_program(watchdog, profile=profile)
    matches = [index for index in range(len(words) - 3)
               if words[index:index + 4] ==
               [wait_pin(2, 0), shift(1), wait_pin(2, 1), loop(index)]]
    if len(matches) != 1:
        raise ValueError("the baseline reply loop no longer has the expected form")
    reply = matches[0]
    if variant == "early_reply":
        words[reply:reply + 2] = [shift(1), wait_pin(2, 0)]
    return Program(words, {"reply": reply})
