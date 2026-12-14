# SPDX-License-Identifier: Apache-2.0
"""Decode the saved SPI pin transitions, including three altered-trace controls."""

import json
from zipfile import ZipFile

from run import HERE, ROOT, base, cases, command, inputs, transactions
from decode import spi_trace, require


def corrupt(trace, byte):
    """Flip MISO for a whole bit in the final read. Leave all host edges alone."""
    rows = trace.splitlines()
    index = max(
        i
        for i in range(1, len(rows))
        if rows[i].split()[1][0] == 48 and rows[i - 1].split()[1][0] == 49
    )
    # First data bit, or the first bit of the final CRC byte.
    t0 = int(rows[index].split()[0]) + 8 * byte * 2_500_000
    # Drive the altered bit and its successor from their falling edges.
    # This avoids adding a narrow pulse when the original bit changed.
    step = 2_500_000
    levels = {int(s): v[3] for s, v in (r.split() for r in rows)}
    bits = (levels[t0 + step // 2] ^ 1, levels[t0 + step + step // 2])
    out = []
    for row in rows:
        s, v = row.split()
        if t0 <= int(s) < t0 + 2 * step:
            v = v[:3] + bytes([bits[(int(s) - t0) // step]]) + v[4:]
        out.append(s + b" " + v)
    return b"\n".join(out) + b"\n"


def controls(trace):
    # Pulse MISO after the first response sample, leaving every sample intact.
    anchor = b"126250000 01111\n"
    require(anchor in trace, "missing first response clock")
    glitch = trace.replace(anchor, anchor + b"126350000 01101\n126450000 01111\n", 1)
    try:
        spi_trace(glitch, list(transactions("sector-A")))
    except ValueError as error:
        require(str(error) == "MISO changed while SCK was high", str(error))
    else:
        raise ValueError("missed an extra MISO pulse")
    for byte in (10, 523):
        try:
            spi_trace(corrupt(trace, byte), list(transactions("sector-A")))
        except ValueError as error:
            require(f"frame 3 byte {byte}:" in str(error), str(error))
        else:
            raise ValueError("missed a changed output bit")


def record(read):
    require(
        command(0, 0).hex() == "400000000095"
        and command(8, 0x1AA).hex() == "48000001aa87",
        "command CRC7",
    )
    inventory = json.loads(
        (ROOT / "results/build7/census/delay-inputs.json").read_text()
    )
    result = dict(
        images=inputs(),
        bench=base.digest((HERE / "block.sv").read_bytes()),
        netlist=base.FREEZE["files"][base.NET],
        cases={},
    )
    for name, seed, extended, phase in cases():
        raw = read(name)
        outcome = spi_trace(raw, list(transactions(seed, extended)))
        if name == "standard":
            reference = raw
            controls(raw)
        if name == "functional":
            require(reference == raw, "functional trace differs from RTL")
        timing = {v.split("_")[1]: data for v, data in inventory["views"].items()}
        if name in timing:
            outcome.update(
                sdf=timing[name]["adapted"],
                skipped_timing_checks=timing[name]["skipped_sections"],
            )
        outcome.update(launch_offset_ps=phase, seed=seed, pins=base.digest(raw))
        result["cases"][name] = outcome
    return result


def main():
    with ZipFile(HERE / "captures.zip") as data:
        actual = record(lambda name: data.read(name + ".txt"))
    require(
        actual == json.loads((HERE / "results.json").read_text()),
        "different manifest or results",
    )
    for name, row in actual["cases"].items():
        print(
            name,
            "read CRCs",
            ", ".join(v["crc"] for v in row["readbacks"]),
            "shortest setup",
            row["setup_ps"],
            "ps",
        )
    print(
        "PASS  One 512-byte sector. RTL and functional pins agree. All three altered traces rejected."
    )


if __name__ == "__main__":
    main()
