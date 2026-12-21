# SPDX-License-Identifier: Apache-2.0
"""Two three-engine strategies for the first pulse on the unmodified RTL."""

import argparse
from pathlib import Path
import subprocess

from run import HERE, ROOT, PROFILE, base, p, require


def packing():
    # At the two branches, bit 0 is reader clock A and bit 2 is clock B.
    # At the OUT instruction their respective DOUT pins are bits 1 and 3.
    def branch(pin, target):
        return p.jump_pin(pin, 1, target, PROFILE)

    def park(location):
        return p.jump(location, PROFILE)

    return {
        "packed": [
            p.out(0),
            p.direction(10),
            p.wait(50),  # Slots 0..2
            branch(0, 9),  # 3
            branch(2, 7),  # 4. A low
            p.out(0),
            park(6),  # 5..6. Both low
            p.out(8),
            park(8),  # 7..8. Only B
            branch(2, 12),  # 9. A high
            p.out(2),
            park(11),  # 10..11. Only A
            p.out(10),
            park(13),  # 12..13. Both high
        ],
        "ignore_b": [p.out(0), p.direction(10), p.load(1), p.edge_shift(0, 1, 1), park(4)],
        "single": [p.out(0), p.direction(2), p.load(1), p.edge_shift(0, 1, 1), park(4)],
    }


def expected():
    lines = []
    for strategy in ("ignore_b", "packed"):
        lines.append(strategy)
        for mask in range(16):
            lines.append(f"mask {mask:x}")
            early = mask & (13 if strategy == "ignore_b" else 12)
            late = mask if strategy == "packed" else early
            if early:
                lines.append(f"79000 D {early:x}")
            lines.append(f"100000 sample {early:x}")
            if late != early:
                lines.append(f"119000 D {late:x}")
            lines.append(f"120000 sample {late:x}")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    work = parser.parse_args().out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    for name, image in packing().items():
        p.validate_words(image, profile=PROFILE, instruction_set="word16-v1")
        (work / (name + ".hex")).write_text("".join(f"{w:04x}\n" for w in image))
    files = [ROOT / "test/models/ihp" / f for f in base.RAM] + [ROOT / "src" / f for f in base.RTL]
    for f in files + [base.LOADER]:
        require(base.digest(f.read_bytes()) == base.FREEZE["files"][f.name], f.name)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "three",
            "-I",
            base.LOADER.parent,
            "-o",
            "three.vvp",
            *files,
            HERE / "three.sv",
        ],
        check=True,
        cwd=work,
    )
    log = subprocess.check_output(["vvp", "three.vvp"], cwd=work, text=True)
    (work / "run.log").write_text(log)
    lines = log.splitlines()
    require(
        lines[:-1] == expected() and "$finish called" in lines[-1], "unexpected three-core trace"
    )
    (work / "three.txt").write_text("\n".join(lines[:-1]) + "\n")
    require(
        (work / "three.txt").read_bytes() == (HERE / "three.txt").read_bytes(),
        "different three-engine recording",
    )
    print("Ignoring B gets 8/16 right by 100 ns. Packing gets 4/16 at 100 ns and 16/16 by 119 ns.")


if __name__ == "__main__":
    main()
