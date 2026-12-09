# SPDX-License-Identifier: Apache-2.0
"""Derive the two retry guests and their harnesses from the original driver study."""
from pathlib import Path
from shutil import copyfile

from experiments.build7.driver_matrix import verify

SOURCE = verify.HERE
HERE = Path(__file__).resolve().parent


def replace_once(name, old, new):
    data = (SOURCE / name).read_text()
    if data.count(old) != 1:
        raise ValueError(f"expected one occurrence of {old!r} in {name}")
    return data.replace(old, new)


def prepare(root):
    controls = root / "controls"
    controls.mkdir()
    copyfile(SOURCE / "guest.py", controls / "guest.py")
    (controls / "standalone.py").write_text(
        replace_once("standalone.py", "Linux version 6.12.0 ", "Linux version 7.3.8 ")
    )
    for name, call in (("retry", 6), ("pin-retry", 9)):
        folder = root / name
        folder.mkdir()
        copyfile(SOURCE / "wire.h", folder / "wire.h")
        wait = "        sleep_for_cache_expiry();"
        mark = rf'''        if (i == {call})
            printf("MATRIX_RETRY_START ms=%lld\n", monotonic_ms());
        else
            sleep_for_cache_expiry();'''
        (folder / "guest.c").write_text(replace_once("guest.c", wait, mark))

    pins = root / "pin-retry"
    for name in ("guest.py", "firmware.py", "pins_tb.sv"):
        copyfile(SOURCE / name, pins / name)
    (pins / "trial.py").write_text(replace_once("run.py", "len(phases(driver))", "12"))
    for name in ("prepare.sh", "run.py", "verify.py", "negative.py"):
        copyfile(HERE / "pin-retry" / name, pins / name)
    for name in ("build.sh", "retry-guest.sh", "check.py", "retry.py"):
        copyfile(HERE / name, root / name)


if __name__ == "__main__":
    prepare(Path.cwd())
