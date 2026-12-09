# SPDX-License-Identifier: Apache-2.0
"""Read only resolved public pads with an unmodified external protocol decoder."""
import argparse
import csv
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from .inventory import HERE, offline


def read_csv(path):
    with Path(path).open(newline="") as stream:
        reader = csv.reader(stream)
        if next(reader) != ["ns", "host", "drive", "pads", "oe"]:
            raise ValueError("expected ns,host,drive,pads,oe")
        return [(int(t), int(host, 16), int(drive, 16), int(pads, 16), int(oe, 16))
                for t, host, drive, pads, oe in reader]


def project(rows, pins, step_ns=20):
    """Drop unrelated pins and duplicate levels. Reject sample-grid collisions."""
    if type(step_ns) is not int or step_ns < 1 or 1_000_000_000 % step_ns:
        raise ValueError("sampling interval must divide one second")
    if not pins or any(type(pin) is not int or not 0 <= pin < 8 for pin in pins):
        raise ValueError("expected public pin indices 0 through 7")
    if len(set(pins)) != len(pins):
        raise ValueError("duplicate public pin")
    mask = sum(1 << pin for pin in pins)
    points = []
    last = -1
    for ns, host, drive, pads, oe in rows:
        if type(ns) is not int or ns < last or ns < 0:
            raise ValueError("negative or unordered timestamp")
        if type(pads) is not int or not 0 <= pads <= 255:
            raise ValueError("invalid pad value")
        if not points and ns != 0:
            raise ValueError("capture must include the initial pin levels at time zero")
        last = ns
        state = pads & mask
        if not points or state != points[-1][1]:
            sample = ns // step_ns
            if points and sample <= points[-1][0]:
                raise ValueError("pad transitions collide on the sample grid")
            points.append((sample, state))
    if not points or last // step_ns <= points[-1][0]:
        raise ValueError("missing terminal sample after the last transition")
    return points, last // step_ns


def vcd(rows, pins, step_ns):
    points, end = project(rows, pins, step_ns)
    lines = ["$timescale 1ns $end", "$scope module public_pins $end"]
    for pin in pins:
        lines.append(f"$var wire 1 {chr(65+pin)} P{pin} $end")
    lines += ["$upscope $end", "$enddefinitions $end"]
    previous = None
    for sample, state in points:
        lines.append(f"#{sample * step_ns}")
        for pin in pins:
            if previous is None or (state ^ previous) & (1 << pin):
                lines.append(f"{state >> pin & 1}{chr(65+pin)}")
        previous = state
    lines.append(f"#{end * step_ns}")
    return ("\n".join(lines) + "\n").encode("ascii")


def native_session(rows, pins, step_ns):
    """Supply sample rate before decoder startup, as required by packaged SWIM."""
    points, end = project(rows, pins, step_ns)
    target = BytesIO()
    metadata = ["[global]", "sigrok version=0.5.2", "[device 1]", "capturefile=logic-1",
                "total probes=8", f"samplerate={1_000_000_000 // step_ns} Hz", "unitsize=1"]
    metadata.extend(f"probe{index + 1}=P{index}" for index in range(8))
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("version", "2")
        archive.writestr("metadata", "\n".join(metadata) + "\n")
        with archive.open("logic-1-1", "w") as signal:
            for (start, state), (stop, _) in zip(points, points[1:] + [(end, None)]):
                for begin in range(start, stop, 65536):
                    signal.write(bytes([state]) * min(stop - begin, 65536))
    return target.getvalue()


@lru_cache(maxsize=1)
def inventory():
    return json.loads((HERE / "inventory.json").read_text())


def decode(rows, decoder, channels, options=None, *, step_ns=20, annotations=None):
    """Return sigrok annotations, including warnings. The caller grades their meaning."""
    spec = inventory()[decoder]
    if spec["status"] != "eligible":
        raise ValueError(f"{decoder} is outside the eight-pad catalogue")
    allowed = set(spec["required"] + spec["optional"])
    if set(channels) - allowed or set(spec["required"]) - set(channels):
        raise ValueError(f"unexpected or missing channels for {decoder}")
    if spec["one_of"] and not set(spec["one_of"]).intersection(channels):
        raise ValueError(f"supply one of {spec['one_of']}")
    pins = sorted(channels.values())
    parts = [decoder] + [f"{k}=P{pin}" for k, pin in sorted(channels.items())]
    for key, value in sorted((options or {}).items()):
        if key in allowed or not re.fullmatch(r"[A-Za-z0-9_]+", key):
            raise ValueError("invalid decoder option key")
        if not str(value) or re.search(r"[:,=\n\r]", str(value)):
            raise ValueError("invalid decoder option value")
        parts.append(f"{key}={value}")
    annotation = decoder
    if annotations is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", annotations):
            raise ValueError("supply a single annotation class")
        annotation += "=" + annotations
    args = ["-P", ":".join(parts), "-A", annotation, "--protocol-decoder-samplenum"]
    if decoder == "swim":
        # The CLI needs a seekable session file. It lives only in the container's tmpfs.
        command = 'cat > /tmp/pins.sr && exec sigrok-cli -i /tmp/pins.sr "$@"'
        raw = offline("sh", "-c", command, "session", *args,
                      payload=native_session(rows, pins, step_ns))
    else:
        raw = offline("sigrok-cli", "-i", "-", "-I",
                      f"vcd:downsample={step_ns}:skip=0:compress=0", *args,
                      payload=vcd(rows, pins, step_ns))
    result = []
    for line in raw.decode().splitlines():
        match = re.fullmatch(r"(\d+)-(\d+) " + re.escape(decoder) + r"-1: (.*)", line)
        if not match:
            raise ValueError(f"unexpected sigrok annotation {line!r}")
        start, end, text = match.groups()
        if int(end) < int(start):
            raise ValueError(f"negative annotation width {line!r}")
        result.append(dict(start_ns=int(start) * step_ns, end_ns=int(end) * step_ns,
                           decoder=decoder, text=text))
    if not result:
        raise ValueError("the selected decoder produced no annotations")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("decoder", choices=sorted(inventory()))
    parser.add_argument("channels", type=json.loads, help='channel map, e.g. {"mdc":0,"mdio":1}')
    parser.add_argument("--options", type=json.loads)
    parser.add_argument("--step-ns", type=int, default=20)
    parser.add_argument("--annotations")
    args = parser.parse_args()
    records = decode(read_csv(args.trace), args.decoder, args.channels, args.options,
                     step_ns=args.step_ns, annotations=args.annotations)
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
