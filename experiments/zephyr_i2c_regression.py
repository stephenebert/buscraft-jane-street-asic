#!/usr/bin/env python3
"""Check authentic Zephyr ISR changes under explicit register-boundary fixtures.

This is not a CPU, RTOS or pin-level STM32 simulation. Hardware progress is
supplied explicitly, including START/STOP completion. Repeated interrupt
requests in an unchanged fixture do not establish a physical CPU freeze.
"""

import argparse
import hashlib
import json
from pathlib import Path

from zephyr_i2c_source import build_accessors


ROOT = Path(__file__).resolve().parents[1]
SB, ADDR, BTF, ADD10, STOPF, RXNE, TXE = (1, 2, 4, 8, 16, 64, 128)
BERR, ARLO, AF, OVR = (256, 512, 1024, 2048)
ITERREN, ITEVTEN, ITBUFEN = (256, 512, 1024)
START, STOP = (256, 512)
IRQ_ENABLES = ITERREN | ITEVTEN | ITBUFEN
ERROR_FLAGS = BERR | ARLO | AF | OVR | (1 << 12) | (1 << 14) | (1 << 15)
MSG_STOP = 2


def interrupt_requests(snapshot):
    """RM0090 Figure 245 gates, evaluated independently of the driver C.

    Only request levels are represented. NVIC pending state, priorities,
    instruction timing and thread scheduling are outside this function.
    """
    cr2, sr1 = snapshot["cr2"], snapshot["sr1"]
    event_flags = sr1 & (SB | ADDR | BTF | ADD10 | STOPF)
    buffer_flags = sr1 & (TXE | RXNE) if cr2 & ITBUFEN else 0
    return {
        "event": bool(cr2 & ITEVTEN and (event_flags or buffer_flags)),
        "error": bool(cr2 & ITERREN and sr1 & ERROR_FLAGS),
    }


def sample(driver):
    state = driver.snapshot()
    return {**state, "requests": interrupt_requests(state)}


def initialize(driver, *, is_write=True, length=0, sr1=TXE,
               flags=0, cr2=IRQ_ENABLES):
    driver.reset(is_write=is_write, length=length, flags=flags,
                 payload=bytes([0xA5, 0x3C, 0x81, 0x7E]))
    driver.set_registers(cr1=1, cr2=cr2, sr1=sr1, sr2=7)


def service_requests(driver, budget=8):
    """Bounded priority choice for this fixture, not a Cortex-M scheduler."""
    trace = []
    for _ in range(budget):
        before = sample(driver)
        requests = before["requests"]
        if not any(requests.values()):
            break
        if requests["error"]:
            kind, result = "error", driver.error()
        else:
            kind, result = "event", None
            driver.event()
        trace.append({"handler": kind, "return": result,
                      "before": before, "after": sample(driver)})
    return {"calls": len(trace), "trace": trace,
            "request_remains": any(interrupt_requests(driver.snapshot()).values())}


def complete_stop(driver):
    """Explicit successful controller STOP in the fixture, not merely a CR1 write."""
    state = driver.snapshot()
    driver.set_registers(cr1=state["cr1"] & ~STOP,
                         sr1=state["sr1"] & ~(TXE | BTF),
                         sr2=state["sr2"] & ~7)


def complete_start(driver):
    """Explicit START arrival: clear TXE/BTF, assert the higher-priority SB."""
    state = driver.snapshot()
    driver.set_registers(cr1=state["cr1"] & ~START,
                         sr1=(state["sr1"] & ~(TXE | BTF)) | SB,
                         sr2=3)


def run_regression():
    drivers, provenance = build_accessors()
    expected_versions = ("before", "error_fix", "completion_fix", "after")
    assert tuple(drivers) == expected_versions
    checks = []
    records = {}

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    for version, driver in drivers.items():
        record = {"error_boundaries": [], "controls": {}}
        records[version] = record
        # A set TXE at teardown is a stated precondition, not a derived NACK effect.
        for error_name, error_bit in (("nack", AF), ("arbitration", ARLO),
                                      ("bus", BERR), ("overrun", OVR)):
            for pending_txe in (False, True):
                initialize(driver, sr1=error_bit | (TXE if pending_txe else 0))
                before = sample(driver)
                result = driver.error()
                after = sample(driver)
                check(version + ":" + error_name + ":error_return:" + str(pending_txe),
                      result == -5)
                check(version + ":" + error_name + ":clear_error:" + str(pending_txe),
                      not after["requests"]["error"])
                check(version + ":" + error_name + ":completion:" + str(pending_txe),
                      after["completion_gives"] == 1)
                check(version + ":" + error_name + ":pending_event:" + str(pending_txe),
                      after["requests"]["event"] == (version == "before" and pending_txe))
                record["error_boundaries"].append({
                    "error": error_name, "initial_txe": pending_txe,
                    "before": before, "return": result, "after": after})

        # Address NACK does not manufacture a TXE flag. All versions quiesce here.
        initialize(driver, length=2, sr1=AF)
        address_nack = service_requests(driver)
        check(version + ":address_nack_no_storm",
              address_nack["calls"] == 1 and not address_nack["request_remains"])
        check(version + ":address_nack_no_data_write",
              driver.snapshot()["transmitted_bytes"] == [])
        record["controls"]["address_nack_without_txe"] = address_nack

        # Deliberately supplied completion boundary with BUF still enabled.
        initialize(driver, flags=MSG_STOP)
        completion = service_requests(driver)
        remains = version in ("before", "error_fix")
        check(version + ":completion_boundary", completion["request_remains"] == remains)
        record["completion_boundary_no_hardware_progress"] = completion
        complete_stop(driver)
        check(version + ":hardware_stop_quenches_txe",
              not any(interrupt_requests(driver.snapshot()).values()))
        record["controls"]["completed_stop"] = sample(driver)

        # The normal final-byte path already disables BUF in the old driver.
        initialize(driver, length=1)
        driver.set_pipeline(tx_shift_empty=True)
        driver.event()
        after_byte = sample(driver)
        check(version + ":normal_final_byte_masks_buffer",
              after_byte["length"] == 0 and not after_byte["cr2"] & ITBUFEN)
        check(version + ":normal_final_byte_payload",
              after_byte["transmitted_bytes"] == [0xA5])
        check(version + ":first_byte_moves_to_shift", bool(after_byte["sr1"] & TXE))
        driver.set_registers(sr1=BTF | TXE)
        normal_completion = service_requests(driver)
        check(version + ":normal_write_completion",
              not normal_completion["request_remains"] and
              driver.snapshot()["completion_gives"] == 1)
        record["controls"]["normal_final_byte"] = after_byte
        record["controls"]["normal_write_completion"] = normal_completion

        # Stale transmit status while software has selected the read direction.
        initialize(driver, is_write=False, length=1)
        driver.set_registers(cr1=1 | START)
        handoff = service_requests(driver)
        check(version + ":read_handoff_boundary",
              handoff["request_remains"] == (version != "after"))
        record["read_handoff_no_hardware_progress"] = handoff
        complete_start(driver)
        start = service_requests(driver)
        check(version + ":start_arrival_recovers_handoff",
              start["calls"] == 1 and not start["request_remains"] and
              driver.snapshot()["transmitted_bytes"] == [0xA1])
        record["controls"]["completed_start"] = start
        # Address reception then a byte must work even after the new mask.
        driver.set_registers(sr1=ADDR, sr2=3)
        driver.event()
        addr = sample(driver)
        check(version + ":address_allows_receive", bool(addr["cr2"] & ITBUFEN))
        driver.set_registers(sr1=RXNE, dr=0x69)
        read = service_requests(driver)
        check(version + ":receive_after_handoff",
              not read["request_remains"] and driver.snapshot()["length"] == 0 and
              driver.snapshot()["buffer"][0] == 0x69 and
              driver.snapshot()["completion_gives"] == 1)
        record["controls"]["read_address"] = addr
        record["controls"]["received_byte"] = read

        # Clearing the enable is effective; forcibly calling an ISR is not a request.
        for cr2 in (0, ITERREN, ITEVTEN, ITBUFEN):
            initialize(driver, cr2=cr2)
            quiet = service_requests(driver)
            check(version + ":gated_txe:" + str(cr2), quiet["calls"] == 0)
        initialize(driver, sr1=0)
        before = sample(driver)
        check(version + ":no_error_return", driver.error() == 0)
        check(version + ":no_error_side_effect", sample(driver) == before)

    return {
        "status": "passed", "checks": len(checks), "check_names": checks,
        "scope": "Authentic compiled ISR functions under declared register-boundary fixtures.",
        "finding": "Three changes suppress pending interrupts in their specified boundary states; normal address NACK and final-byte controls already quiesce before the fixes.",
        "limits": [
            "No CPU, RTOS scheduler, complete firmware, physical pins or MCU is executed.",
            "Initial boundary states are supplied; their reachability from a bus transaction is not proved.",
            "Repeated calls without hardware progress do not prove an infinite physical interrupt storm.",
            "Explicit completed START and STOP controls quench the original pending transmit condition.",
            "An ordinary absent-target/address-NACK is not a demonstrated failure trigger here.",
        ],
        "provenance": provenance,
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "versions": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "results/zephyr_i2c_regression.json")
    args = parser.parse_args()
    args.output = args.output.resolve()
    inputs = (Path(__file__).resolve(), Path(__file__).with_name("zephyr_i2c_source.py").resolve())
    if args.output in inputs:
        parser.error("Report must not overwrite experiment source")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"status": "incomplete"}) + "\n")
    report = run_regression()
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("{}: {} checks across four upstream revisions".format(
        report["status"], report["checks"]))
    print("Scope: compiled handlers and explicit register fixtures, not a physical freeze.")
    print("Report: " + str(args.output))


if __name__ == "__main__":
    main()
