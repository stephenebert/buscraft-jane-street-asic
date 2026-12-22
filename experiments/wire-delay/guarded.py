# SPDX-License-Identifier: Apache-2.0
"""Guard a copy of a direct 1 ps Build 7 delay bench or run its compiled VVP."""

import argparse
from pathlib import Path
import subprocess
import sys

from wire_delay import instrument, run_verified


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    copy = actions.add_parser("instrument", help="create a guarded bench before compilation")
    copy.add_argument("source", type=Path)
    copy.add_argument("output", type=Path, help="new file, never overwritten")
    copy.add_argument("--dut", default="dut", help="instance path in the annotation call")
    copy.add_argument("--macro", help="optional macro enabling the timed build")
    run = actions.add_parser("run", help="launch VVP with one registered +SDF= argument")
    run.add_argument("--iverilog", default="iverilog", help="compiler for the small calibration")
    run.add_argument("command", nargs=argparse.REMAINDER, help="vvp [options] file.vvp +SDF=...")
    args = parser.parse_args(argv)
    if args.action == "instrument":
        text = instrument(args.source.read_text(), args.dut, args.macro)
        with args.output.open("x") as stream:
            stream.write(text)
    else:
        if not args.command or sum(arg.startswith("+SDF=") for arg in args.command) != 1:
            parser.error("expected vvp, a compiled bench and one +SDF= argument")
        run_verified(args.command, iverilog=args.iverilog, check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Timing check failed. {exc}")
