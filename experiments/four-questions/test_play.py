# SPDX-License-Identifier: Apache-2.0
"""Compare model transactions with captured pins. Use --run DIR for raw runs."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
from firmware import images  # noqa: E402
from verify import function, i2c, require, settle, spi  # noqa: E402


NODE = """
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const {play} = require('./play.js');
const {words, cases} = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = {};
for (const [key, args] of Object.entries(cases)) results[key] = play(words, ...args);

// Test the two classic browser scripts in a context without require or module.
const ctx = vm.createContext({words, args:cases['rtl-demo']});
for (const path of ['../../demo/playground/machine.js', 'play.js'])
  vm.runInContext(fs.readFileSync(path, 'utf8'), ctx);
const browser = vm.runInContext('JSON.stringify(FourQuestions.play(words, ...args))', ctx);
assert.deepEqual(JSON.parse(browser), results['rtl-demo']);

// Make the first word of each image illegal in turn. All five must execute.
for (let i = 0; i < words.length; i++) {
  const broken = words.map(w => w.slice());
  broken[i][0] = 2;
  assert.throws(() => play(broken, ...cases['rtl-demo']), /Engine /);
}

// Invert E1's first SPI SHIFT. Only the high bit of each SPI reply may change.
const altered = words.map(w => w.slice());
const index = altered[1].indexOf(0x5001);
assert.ok(index >= 0);
altered[1][index] ^= 8;
const before = results['rtl-demo'];
assert.deepEqual(play(altered, ...cases['rtl-demo']),
                 {...before, spi:before.spi.map(y => y^128)});
process.stdout.write(JSON.stringify(results));
"""


def captures(folder, words):
    if folder:
        for trace in sorted(folder.glob("*/trace.txt")):
            path = trace.parent
            for name, image in zip(("e0", "e1", "e2", "e3", "i2c"), words):
                data = (path / (name + ".hex")).read_text().split()
                require([int(w, 16) for w in data] == image, "image changed in " + path.name)
            config = (path / "case.txt").read_text().split()
            yield path.name, int(config[5], 16), int(config[6], 16), trace.read_bytes()
    else:
        config = json.loads((HERE / "record.json").read_text())
        with ZipFile(HERE / "pins.zip") as pins:
            for key, case in config["cases"].items():
                yield key, case[0], case[1], pins.read(key + ".txt")


def expected(probes, spi_bytes, i2c_bytes):
    # The last receipt of a question supersedes its earlier noisy reply.
    answers = dict(probes)
    signatures = [
        sum(((y >> j) & 1) << k for k, y in enumerate(answers.values())) for j in range(8)
    ]
    return dict(probes=probes, spi=spi_bytes, i2c=i2c_bytes, signatures=signatures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path)
    args = parser.parse_args()
    words = [list(w) for w in images()]
    cases, want = {}, {}
    for key, cable, mask, data in captures(args.run, words):
        rows = list(settle(data))
        probes = spi([r for r in rows if r[1] == 1], True)
        serial = spi([r for r in rows if r[1] == 2], False)
        bus = i2c([r for r in rows if r[1] == 4])
        cases[key] = [cable, mask, [x for x, _ in serial], [x for x, _ in bus]]
        want[key] = expected([list(p) for p in probes], [y for _, y in serial], [y for _, y in bus])
    n = len(cases)
    require(
        {"rtl-demo", "rtl-clean", "rtl-every-byte", "rtl-two-errors"} <= cases.keys(),
        "missing required pin captures",
    )
    require(
        all(len(set(inputs)) == 256 for inputs in cases["rtl-every-byte"][2:]),
        "expected full byte coverage on both interfaces",
    )

    # Model-only additions. Hold the wiring and requests fixed for every bit
    # error and place signatures 12..15 together on each worker in turn.
    for cable in ("4b5a6978", "69784b5a"):
        inputs, bus = list(range(256)), [0, 0x5A, 255]
        serial = [function(cable, x) for x in inputs]
        for mask in [0] + [1 << j for j in range(32)]:
            key = f"model-{cable}-{mask:08x}"
            probes = [
                [x, serial[x] ^ ((mask >> (8 * i)) & 255)] for i, x in enumerate((0, 170, 204, 240))
            ]
            if mask:
                x = probes[(mask.bit_length() - 1) // 8][0]
                probes.append([x, serial[x]])
            cases[key] = [int(cable, 16), mask, inputs, bus]
            want[key] = expected(probes, serial, [serial[x] for x in bus])

    request = json.dumps(dict(words=words, cases=cases))
    got = json.loads(
        subprocess.check_output(["node", "-e", NODE], input=request, text=True, cwd=HERE)
    )
    for key, fields in want.items():
        for field, value in fields.items():
            require(got[key][field] == value, f"{key}: {field} mismatch")
    print(
        f"PASS: model probes and replies agree with {n} pin captures, including all"
        " 256 SPI and I2C inputs. Browser-script mode and inverted SHIFT checked."
    )
    print("Model only: two cables, each clean and with all 32 single-bit errors.")


if __name__ == "__main__":
    main()
