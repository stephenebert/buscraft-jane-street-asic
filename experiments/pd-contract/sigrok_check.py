# SPDX-License-Identifier: Apache-2.0
"""Optional adapter for the pinned Python decoder. Feed only resolved CC edges."""

import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

from experiments.build7.blind.run import digest, require


def cross_check(path, rows, frames):
    inventory = (
        Path(__file__).resolve().parents[1] / "build7/census/external/inventory.json"
    )
    reference = json.loads(inventory.read_text())["usb_power_delivery"]["sha256"]
    require(digest(path.read_bytes()) == reference, "unexpected decoder version")
    api = SimpleNamespace(
        Decoder=object,
        SRD_CONF_SAMPLERATE=0,
        OUTPUT_ANN=1,
        OUTPUT_META=2,
        OUTPUT_BINARY=3,
    )
    with patch.dict(sys.modules, {"sigrokdecode": api}):
        decoder = runpy.run_path(str(path))["Decoder"]()
    decoder.options = {"fulltext": "yes"}
    decoder.register = lambda code, **kwargs: code
    decoder.metadata(api.SRD_CONF_SAMPLERATE, 1_000_000_000)
    decoder.start()
    annotations = [[] for _ in decoder.annotations]

    def put(start, end, output, value):
        if output == api.OUTPUT_ANN:
            annotations[value[0]].append(value[1][0])

    # Reproduce this decoder's wait for either a CC edge or a 1 ms timeout.
    times = iter(
        t
        for (_, _, _, old, _), (t, _, _, pad, _) in zip(rows, rows[1:])
        if (old ^ pad) & 1
    )
    edge = next(times)
    decoder.samplenum = 0

    class EndOfInput(Exception):
        pass

    def wait(conditions):
        nonlocal edge
        require(conditions == [{0: "e"}, {1: "e"}, {"skip": 1_000_000}], "decoder wait")
        t = min(edge, decoder.samplenum + 1_000_000)
        if t > rows[-1][0]:
            raise EndOfInput
        decoder.samplenum = t
        if t == edge:
            edge = next(times, float("inf"))

    decoder.wait = wait
    decoder.put = put
    try:
        decoder.decode()
    except EndOfInput:
        pass
    packets = [msg for _, _, msg, _ in frames]
    require(
        annotations[2] == ["SOP"] * len(frames)
        and annotations[6] == ["EOP"] * len(frames),
        "sigrok framing",
    )
    require(
        annotations[3] == ["H:" + m[:2][::-1].hex() for m in packets], "sigrok header"
    )
    require(
        annotations[4] == ["[0]" + m[2:6][::-1].hex() for m in packets if len(m) > 6],
        "sigrok payload",
    )
    require(
        annotations[5] == ["CRC:" + m[-4:][::-1].hex() for m in packets], "sigrok CRC"
    )
    require(
        len(annotations[8]) == sum(not valid for *_, valid in frames)
        and all(w.startswith("Bad CRC") for w in annotations[8]),
        "sigrok warnings",
    )
    # The decoder's full-text timestamp can refer to the last idle timeout.
    # Use only its packet interpretation. Check actual edge times separately.
    for text in annotations[12]:
        print("  " + text.split("ms): ", 1)[-1])
    for warning in annotations[8]:
        print("  " + warning)
