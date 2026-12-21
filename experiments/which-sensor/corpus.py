# SPDX-License-Identifier: Apache-2.0
"""Read only the controller wires and target SDA enables from the archived matrix."""

import csv
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import combinations, zip_longest
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "evidence/linux-evidence.zip"
STOCK = "linux-evidence/matrix/work/stock/rtl/"


def require(ok, why):
    if not ok:
        raise ValueError(why)


@dataclass(frozen=True)
class Transfer:
    address: int
    command: bytes
    reply: bytes | None  # None means address NACK, b"" means write only
    data_start: int | None  # zero-based index into all rising SCL edges


@dataclass(frozen=True)
class Case:
    host: tuple  # (ns, SCL:SDA), SDA = 1 means released
    rises: tuple  # (ns, SDA output enable), including Sr/STOP setup
    calls: tuple  # exchange boundaries and wire bytes


def decode(rows):
    """Segment using START/Sr/STOP, never the adapter's mark or last-byte pins."""
    host, rises, calls = [], [], []
    sampled = []
    old = 3
    start = None
    addr = None
    command = b""
    previous = -1
    for t, h, oe in rows:
        require(t > previous and h in range(4) and oe in (0, 1), "malformed row")
        previous = t
        require(not oe or h & 1, f"two drivers at {t} ns")
        if not host or host[-1][1] != h:
            host.append((t, h))
        if h & 2 and not old & 2:
            require(start is not None, "stray clock")
            rises.append((t, oe))
            sampled.append((h & 1) & ~oe)
        elif h & old & 2 and (h ^ old) & 1:
            if start is not None:
                # The last rise before a START/STOP is setup, not a ninth data bit.
                stop = len(rises) - 1
                require((stop - start) % 9 == 0 and stop > start, "partial I2C byte")
                data = []
                for i in range(start, stop, 9):
                    byte = 0
                    for bit in sampled[i : i + 8]:
                        byte = 2 * byte + bit
                    data.append(byte)
                require(not any(en for _, en in rises[start : start + 8]), "address driven by target")
                rw = data[0] & 1
                require(addr is None or addr == data[0] >> 1, "address changed")
                addr = data[0] >> 1
                if not rw:
                    require(not command and len(data) >= 2, "unsupported write")
                    command = bytes(data[1:])
                    require(all(rises[i][1] for i in range(start + 8, stop, 9)), "write NACK")
                else:
                    require(h == 3, "read without STOP")
                    require(bool(rises[start + 8][1]) == (len(data) > 1), "read ACK")
                    for i in range(start + 17, stop, 9):
                        require(
                            not rises[i][1] and sampled[i] == int(i + 1 == stop),
                            "missing or premature controller NACK",
                        )
                    reply = bytes(data[1:]) if len(data) > 1 else None
                if h == 3:
                    calls.append(
                        Transfer(
                            addr, command, reply if rw else b"", start + 9 if rw and reply else None
                        )
                    )
                    addr, command = None, b""
            if h == 2:
                start = len(rises)
            else:
                require(start is not None, "stray STOP")
                start = None
        old = h
    require(start is None and host[0] == (0, 3) and old == 3 and calls, "partial trace")
    return Case(tuple(host), tuple(rises), tuple(calls))


def stock():
    require(
        sha256(ARCHIVE.read_bytes()).hexdigest()
        == "43b5829163ee07284eea4e6055d918c7f51d757035ca763f080c3435a0821b18",
        "source archive SHA-256",
    )
    cases = {}
    with ZipFile(ARCHIVE) as z:
        for path in sorted(z.namelist()):
            if not path.startswith(STOCK) or not path.endswith("-121/pins.csv"):
                continue
            name = path.split("/")[-2][:-4]
            reader = csv.reader(z.read(path).decode().splitlines())
            require(next(reader) == ["ns", "host", "drive", "pads", "oe"], "header")
            rows = []
            for ts, host, drive, pads, oe in reader:
                h, en = int(host, 16) & 3, int(oe, 16) & 3
                require(int(drive, 16) & 3 == 3 ^ (h & 1), "controller drive")
                require(en <= 1 and int(pads, 16) & 3 == h & ~en, "open drain")
                rows.append((int(ts), h, en))
            case = decode(rows)
            # Independent record of bytes, used for checking only.
            log = z.read(path.replace("pins.csv", "exchanges.jsonl"))
            events = [json.loads(s) for s in log.splitlines()]
            for event, req in zip(events, case.calls, strict=True):
                require(
                    req.command.hex() == event["tx"]
                    and (req.reply.hex() if req.reply is not None else None) == event["rx"],
                    f"{name} exchange {event['seq']}",
                )
            cases[name] = case
    require(len(cases) == 27, "stock cohort")
    return cases


def equal_temperature(cases):
    """Change only the first thermal reply in the two histories, reusing 32°C wire values."""
    result = cases.copy()
    with ZipFile(ARCHIVE) as z:
        for name, phase, word in (("lm77", 3, "0200"), ("lm92", 4, "1000")):
            path = f"{STOCK}{name}-121/"
            console = z.read(path + "linux-console.log").decode()
            require(f"MATRIX_SAMPLE {phase} errno=0 value=32000 " in console, name)
            marked = [json.loads(s) for s in z.read(path + "exchanges.jsonl").splitlines()]
            (source,) = [r for r in marked if r["mark"] and r["phase"] == phase]
            require(source["rx"] == word, "32 C evidence")
            case = cases[name]
            calls, rises = list(case.calls), list(case.rises)
            first = calls[1]
            require(first.command == b"\x00" and len(first.reply) == 2, "temperature read")
            calls[1] = replace(first, reply=bytes.fromhex(word))
            for i, bit in enumerate(f"{int(word, 16):016b}"):
                j = first.data_start + i + i // 8
                rises[j] = rises[j][0], int(bit == "0")
            result[name] = replace(case, rises=tuple(rises), calls=tuple(calls))
    return result


def divergence(a, b):
    """Earliest distinct host edge, and first conflicting sample before that edge."""
    cut = None
    for x, y in zip_longest(a.host, b.host):
        if x != y:
            cut = min(edge[0] for edge in (x, y) if edge is not None)
            break
    for i, ((at, av), (bt, bv)) in enumerate(zip(a.rises, b.rises), 1):
        if cut is not None and min(at, bt) >= cut:
            break
        require(at == bt, "unmatched SCL")
        if av != bv:
            return cut, (i, at, av, bv)
    return cut, None


def conflicts(cases):
    edges, twins = [], []
    for a, b in combinations(cases, 2):
        cut, conflict = divergence(cases[a], cases[b])
        if conflict:
            i, t, av, bv = conflict
            edges.append(
                dict(names=[a, b], rise=i, ns=t, target_pull_low=[av, bv], controller_diverges_ns=cut)
            )
        elif cut is None:
            twins.append([a, b])
    return edges, twins


def hints(cases):
    """The only forced distinction in this corpus. Reject a changed problem."""
    edges, _ = conflicts(cases)
    require(len(edges) == 1, "expected a single edge")
    a, b = edges[0]["names"]
    return {name: (1,) if name == a else (0,) if name == b else (0, 1) for name in cases}


def first_two(case):
    """Isolate the common configuration read and first temperature read."""
    start = case.calls[1].data_start
    last = start + 18  # STOP setup following two data bytes
    t = case.rises[last][0]
    end = next(i for i, (ns, val) in enumerate(case.host) if ns > t and val == 3)
    return Case(case.host[: end + 1], case.rises[: last + 1], case.calls[:2])


def possible_pulls(cases, prefix, bit=None):
    """Partial table at a clock rise. Empty means no such prefix was observed."""
    require(
        len(prefix) >= 2 and prefix[-1][1] & 2 and not prefix[-2][1] & 2,
        "end the query at an SCL rise",
    )
    options = hints(cases) if bit is not None else {}
    values = set()
    for name, case in cases.items():
        if bit is not None and bit not in options[name]:
            continue
        if case.host[: len(prefix)] == prefix:
            values.add(dict(case.rises)[prefix[-1][0]])
    return values
