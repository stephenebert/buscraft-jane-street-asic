"""Verify mainline guests and reconstruct both devices from each pad independently."""

import csv, sys, json, hashlib
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent))
import check_extra as ex
from audit import load_slots, verify_pins, packed, oe_for
from check_extra import bits, crc

ROM = {1: bytes.fromhex("26 ee 94 f7 27 16 01 f2"), 2: bytes.fromhex("26 ee 87 54 25 16 02 4c")}
ex.ROM = ROM
NAMES = {k: "26-" + v[1:7][::-1].hex() for k, v in ROM.items()}
C = {
    "ab": (1, 3),
    "ba": (2, 3),
    "a": (1, 1),
    "b": (2, 2),
    "both": (3, 3),
    "zero": (1, 1),
    "near": (1, 3),
}


def frame(k, case):
    t = 0 if case == "zero" and k == 1 else {1: 30, 2: 33}[k]
    d = bytes([15, 0, t, 57 + int(case == "near"), 1, 0, 0, 0])
    return d + bytes([crc(d)])


def trial(case):
    where = D / "runs" / case
    for name, sha in json.loads((where / "complete.json").read_text())["files"].items():
        assert hashlib.sha256((where / name).read_bytes()).hexdigest() == sha
    before, after = C[case]
    slots = load_slots(where)
    meta = verify_pins(where, slots)
    host = where / "linux"
    with (host / "adapter.csv").open() as f:
        rows = list(csv.reader(f))[1:]
        assert rows == [[str(s.seq), str(s.mask), "01R"[s.mode], str(s.dq)] for s in slots]
    console = (host / "linux-console.log").read_text()
    assert (
        "Linux version 7.4.0-mainline-a79543c10b20 " in console and "W1 guest exit 0" in console
    )
    log = (host / "sysfs.log").read_text()
    stream = ex.Trace.__new__(ex.Trace)
    stream.at = 0
    stream.slots = slots
    stream.mask = before
    inventory = [k for k in ROM if before & k]
    assert sorted(stream.search() for _ in inventory) == inventory
    assert "Before temperature after slot " + str(stream.at) + "\n" in log
    assert f"W1 slave_count {len(inventory)}\n" in log
    stream.mask = after
    exp = json.loads((where / "readings.json").read_text())
    result = []
    for k in inventory:
        name = NAMES[k]
        assert name in log
        broadcast = len(inventory) == 1
        prefix = b"\xcc" if broadcast else b"\x55" + ROM[k]
        expected = {j: bits(frame(j, case)) for j in ROM if j & (after if broadcast else k)}
        stream.start(prefix + b"\x44")
        attempts = 3 if case == "near" else 1
        for attempt in range(attempts):
            stream.start(prefix + b"\xb8\x00")
            stream.start(prefix + b"\xbe\x00")
            read = [
                stream.take(1, sum(j for j, x in expected.items() if x[i] == 0))
                for i in range(72)
            ]
            wire = packed([s.dq for s in read])
            legs = {}
            for j in expected:
                msg = packed([int(not (s.oe & oe_for(j))) for s in read])
                assert msg == frame(j, case) and crc(msg) == 0
                legs[NAMES[j]] = msg.hex(" ")
            assert (crc(wire) == 0) == (case != "near")
        if case == "near":
            assert wire.hex() == "0f00003a0100000004" and crc(wire[:8]) == 0x4C
            assert (
                exp[name] is None
                and "errno 5" in log
                and (host / (name + "-temperature.errno")).read_text().strip() == "5 EIO"
            )
        else:
            if case in ("ab", "ba", "zero"):
                assert wire.hex() == "0f0000390100000002"
            else:
                assert wire == frame(k, case)
            raw = int.from_bytes(wire[1:3], "little", signed=True)
            assert (
                (host / (name + "-temperature.txt")).read_text() == exp[name] == str(raw) + "\n"
            )
        result.append(
            dict(
                name=name,
                selector=prefix.hex(" "),
                raw=exp[name],
                wire=wire.hex(" "),
                individual=legs,
                attempts=attempts,
                crc=crc(wire[:8]),
            )
        )
    assert stream.at == len(slots)
    return dict(case=case, slots=len(slots), readings=result, **meta)


if __name__ == "__main__":
    print(json.dumps([trial(x) for x in (sys.argv[1:] or list(C))], indent=2))
