# SPDX-License-Identifier: Apache-2.0
"""Run the DS1307 time-register subset via the ordinary loader and I2C pads."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models
from firmware import target, divider, increment


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--quick", action="store_true", help="5 ms instead of 1 s per tick")
    args = cli.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True)
    sources = sram_models(ROOT) + [ROOT / s for s in profile("flex-quad-wide-v1")["rtl_sources"]]
    sizes = []
    for name, words in (("target", target()), ("divider", divider(args.quick)),
                        ("increment", increment())):
        (work / f"{name}.hex").write_text("".join(f"{w:04x}\n" for w in words))
        sizes.append(len(words))
    with (work / "build.log").open("w") as log:
        subprocess.run(["verilator", "--binary", "-j", "4", "-DFUNCTIONAL", "-Wno-fatal",
                        "--top-module", "rtc_tb", "-I" + str(HERE.parent / "hx711_timing"),
                        *sources, HERE / "rtc_tb.sv"], check=True, cwd=work,
                       stdout=log, stderr=subprocess.STDOUT)
    period = 250_000 if args.quick else 50_000_000
    subprocess.run([work / "obj_dir/Vrtc_tb", f"+P={period}",
                    *(f"+{x}={n}" for x, n in zip("ABC", sizes))], check=True, cwd=work)


if __name__ == "__main__":
    main()
