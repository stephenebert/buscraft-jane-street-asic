"""Four intentional misstatements of the immediate retry, on each model."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from verify import BASE, MODELS, check_bus, check_inputs_and_guests, pincheck, read_guest, require


def reject(label, reason, test, *args):
    try:
        test(*args)
    except ValueError as exc:
        require(str(exc) == reason, f"{label}: unexpected rejection: {exc}")
        print(f"{label}: rejected ({reason})")
        return
    raise ValueError(f"{label}: altered history was accepted")


def exercise(prior, model):
    folder = Path("stock", "evidence", model, "lm77-6")
    log = (folder / "linux-console.log").read_text()
    guest = ("stock", "lm77", 6)
    read_guest(log, *guest)
    changed = log.replace("MATRIX_SAMPLE 9 errno=0 value=0 ", "MATRIX_SAMPLE 9 errno=0 value=32000 ")
    reject(f"{model} invented fresh result", "unexpected sysfs results", read_guest, changed, *guest)
    delayed = re.sub(r"MATRIX_RETRY_START ms=(\d+)",
                     lambda m: f"MATRIX_RETRY_START ms={int(m.group(1)) + 8100}", log)
    reject(f"{model} delayed retry", "retry outside cache window", read_guest, delayed, *guest)

    bus = (BASE / folder, "stock", "lm77", prior["pin_tests"]["lm77-6"]["stock"])
    check_bus(folder, *bus)
    with TemporaryDirectory(dir=".") as tmp:
        trial = Path(tmp)
        pins = (folder / "pins.csv").read_text()
        transfers = (folder / "exchanges.jsonl").read_text()
        (trial / "pins.csv").write_text(pins)
        (trial / "exchanges.jsonl").write_text(transfers.replace('"phase": 10,', '"phase": 9,'))
        reject(f"{model} moved traffic into cached read", "guest calls or transfers disagree",
               check_bus, trial, *bus)
        (trial / "exchanges.jsonl").write_text(transfers)
        _, _, alarms, _ = pincheck.decode(folder / "pins.csv")
        # Suppress the fourth pulse, corresponding to the missing read ACK.
        dropped = tuple(f"{t}," for t in alarms[6:8])
        (trial / "pins.csv").write_text("".join(line for line in pins.splitlines(keepends=True)
                                               if not line.startswith(dropped)))
        reject(f"{model} suppressed missing-ACK alarm", "wire transition history", check_bus, trial, *bus)


if __name__ == "__main__":
    prior = check_inputs_and_guests()
    for model in MODELS:
        exercise(prior, model)
