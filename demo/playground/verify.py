# SPDX-License-Identifier: Apache-2.0
"""Compare the standalone lab with the production encoder and Build 7 reference."""

from collections import Counter
from itertools import product
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "test/build7_reference")]
from tools import protocol_program as p  # noqa: E402
from model import Engine, modbus_crc  # noqa: E402


def require(ok, label):
    if not ok:
        raise ValueError(label)


def assembly():
    pin = range(4)
    flag = (False, True)
    addresses = range(512)
    cases = dict(
        halt=(),
        trap=(),
        out=(range(16),),
        wait=(range(4096),),
        jump=(addresses,),
        load=(range(256),),
        copy_rx=(flag,),
        acc_load=(range(256),),
        acc_xor_rx=(),
        acc_add_rx=(),
        crc_msb=(range(256),),
        crc_lsb=(range(256),),
        tx_from_acc=(),
        rx_from_acc=(),
        word_clear=(),
        word_ones=(),
        word_load=(),
        word_read=(),
        word_add=(),
        word_crc16=(),
        data_load=(addresses,),
        data_store=(addresses,),
        shift=(pin, flag, flag),
        count=(range(1, 256),),
        loop=(addresses,),
        wait_pin=(pin, range(2)),
        edge_shift=(pin, range(2), pin),
        in_bit=(pin, flag),
        skip_ne=(range(256),),
        direction=(range(16),),
        jump_pin=(pin, range(2), addresses),
        pause=(),
        limit=(range(4096),),
        set_pin=(pin, range(2), flag),
    )
    for name, ranges in cases.items():
        kwargs = dict(profile="flex-quad-wide-v1") if name in ("jump", "loop", "jump_pin") else {}
        for args in product(*ranges):
            instruction = " ".join([name] + [str(int(n)) for n in args])
            yield instruction, getattr(p, name)(*args, **kwargs)


def main():
    tests = list(assembly())
    data = subprocess.check_output(
        ["node", "probe.js"], cwd=HERE, input=json.dumps([t[0] for t in tests]).encode()
    ).splitlines()
    top = json.loads(data[0])
    require(len(tests) == len(top["words"]), "assembly count")
    for (asm, expected), actual in zip(tests, top["words"]):
        require(actual == expected, asm)
    print(len(tests), "production encodings;", top["invalid"], "invalid examples rejected")
    require(top["sweep"] == [modbus_crc(65535, b) for b in range(256)], "CRC sweep")
    print("Five examples exercised across 256 peer bytes each")
    fields = top["fields"]
    require(set(fields) == set(vars(Engine({}))) - {"image"}, "register set")

    def state(e):
        return [getattr(e, k) for k in fields]

    counts = Counter()
    require(len(data) == 65537, "incomplete word sweep")
    ram = [0] * 512
    for word, line in enumerate(data[1:]):
        e = Engine(
            {0: word}, tx=205, rx=75, acc=147, word=0x101F, pins=10, oe=3, count=2, armed=True
        )
        ram[word & 511] = 0xE8F1
        e.step(6, True, ram, counts)
        require(json.loads(line) == [state(e), ram[word & 511]], f"one step {word:04X}")
    print("65,536 one-step comparisons in one specified initial state")
    total = 0
    for q in top["traces"]:
        engines = [Engine(dict(enumerate(p))) if p else None for p in q["rom"]]
        memory = [0] * 512
        for t, row in enumerate(q["steps"]):
            inputs = 15 if t < 2 else q["samples"][t - 2]
            for i, e in enumerate(engines):
                if e:
                    e.step(inputs, t % 4 == i, memory, counts)
                    require(row[i + 1] == state(e), (q["title"], t, i))
                    total += 1
            require(memory[0] == row[0], "mailbox")
        if q["title"] == "Catch a changed byte":
            require(
                memory[0] == q["byte"] and bool(engines[0].pins & 4) == (q["byte"] != 0x62), "alarm"
            )
        if q["title"] == "Share a word":
            require(engines[1].word == 0xAB39, "shared word")
        if q["title"] == "Update a CRC-16" and q["byte"] == 1:
            require(memory[0] == 0x807E, "CRC")
    print(len(top["traces"]), "example runs,", total, "engine states matched")


if __name__ == "__main__":
    main()
