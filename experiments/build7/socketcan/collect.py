# SPDX-License-Identifier: Apache-2.0
"""Bind the two Linux transcripts and the propagation replay to the same inputs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from .bench import SLOW, fixture, previous, base
from .check import inspect, require
from .trial import HERE, bindings


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def snapshot(out, modes):
    lock = json.loads((HERE / "lock.json").read_text())
    require(
        bindings() == lock["images"] and digest(HERE / "PLAN.md") == lock["contract_sha256"],
        "trial binding",
    )
    base.check_inputs()
    out.mkdir(parents=True, exist_ok=False)
    registered = base.ROOT / "results/build7/census/delay-inputs.json"
    meta = json.loads(registered.read_text())
    views = modes["slow"] / "views"
    require(digest(registered) == digest(views / "inputs.json"), "view provenance")
    require(digest(views / (SLOW + ".sdf")) == meta["views"][SLOW]["adapted"], "propagation delays")
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        previous.setup(scratch, False)
        fixture(scratch)
        common = {s.name: digest(s) for s in scratch.iterdir() if s.name != "traffic.vh"}
        (out / "fixture").mkdir()
        for name in common:
            data = (scratch / name).read_text().splitlines()
            (out / "fixture" / name).write_text("".join(line.rstrip() + "\n" for line in data))
    for mode, source in modes.items():
        d = out / mode
        d.mkdir()
        for name, expected in common.items():
            require(digest(source / name) == expected, "fixture: " + name)
        for name, expected in meta["inputs"].items():
            if name in ("gates.v", "sram.v"):
                if mode != "slow":
                    continue
                path = views / name
            else:
                path = source / name
            require(digest(path) == expected, name)
        log = (source / "log").read_text().splitlines()
        require(log.count("PASS engines active") == 1, "final status")
        checks = [s for s in log if "WARNING" in s.upper()]
        require(
            len(checks) == (3044 if mode == "slow" else 0)
            and all(s.endswith("TIMINGCHECK not supported.") for s in checks),
            "SDF warnings",
        )
        (d / "adapter.txt").write_text(
            "".join(s.rstrip() + "\n" for s in log if "WARNING" not in s.upper())
        )
        for name in ("events.csv", "session.json"):
            copyfile(source / name, d / name)
        if mode != "slow":
            (d / "guest").mkdir()
            for name in ("stream.json", "guest-build.json"):
                copyfile(source / "guest" / name, d / "guest" / name)
            console = (source / "guest/guest.log").read_text().splitlines()
            (d / "guest/guest.txt").write_text("".join(s.rstrip() + "\n" for s in console))
    deps = [
        "../" + folder + "/" + name
        for folder in ("can_transceiver", "can_arbitration")
        for name in ("run.py", "firmware.py", "check.py")
    ]
    deps += [
        "../can_transceiver/can_tb.sv",
        "../blind/run.py",
        "../blind/freeze.json",
        "../census/views.py",
        "../qualification-inputs.sha256",
        "../../hx711_timing/loader_tasks.vh",
        "../../../results/build7/census/delay-inputs.json",
        "../../../tools/protocol_program.py",
        "../../../tools/hardware_profile.py",
        "../../linux_integration/kernel.config",
    ]
    deps += [
        str(p.relative_to(HERE))
        for p in HERE.rglob("*")
        if p.is_file()
        and p.name != "README.md"
        and not p.name.startswith(".")
        and p.suffix != ".pyc"
    ]
    result = dict(
        runs=inspect(out),
        compiled_fixture=common,
        fixture={name: digest(out / "fixture" / name) for name in common},
        inputs=meta["inputs"],
        delay=meta["views"][SLOW],
        files={str(p.relative_to(out)): digest(p) for p in out.rglob("*") if p.is_file()},
        sources={name: digest(HERE / name) for name in deps},
    )
    (out / "receipt.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("rtl", "gates", "slow", "out"):
        cli.add_argument("--" + key, type=Path, required=True)
    args = vars(cli.parse_args())
    snapshot(args.pop("out"), args)
