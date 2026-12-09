"""Bounded control equivalence, model evidence and architectural cost inventory.

Run after experiments.device_pin_gate. No RTL/cell area is inferred here.
"""

import hashlib
import json
import copy
from pathlib import Path
import time

from experiments.device_behavior import Engine, READ, WRITE, FINISH, context, make_program
from experiments.device_dispatch import RuleDispatcher, CpuDispatcher
from experiments.device_rule_scan import ScanDispatcher

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("rules", "cpu", "scan")


def expected(profile, event, address, value, busy):
    # Independent functional expectation, not decoded candidate rules.
    if event == READ and address in (0, 1):
        return True, address + 1
    if profile == "fifo":
        return ((True, 3 if address == 0 else 0)
                if event == FINISH and address in (0, 1) else (False, 0))
    if event == WRITE and address == 1 and not value & ~0x0C0C:
        if value & 0x0C00 == 0x0400:
            return True, 4
        if value & 0x0C00 == 0x0C00 and not busy:
            return True, 3
    return False, 0


def run_control():
    reports = {}
    for profile in ("sensor", "fifo"):
        program = make_program(profile)
        controllers = dict(rules=RuleDispatcher(program.rules), cpu=CpuDispatcher(program.cpu),
                           scan=ScanDispatcher(program.rules))
        totals = {kind: 0 for kind in KINDS}
        maximum = {kind: 0 for kind in KINDS}
        witnesses = {}
        cases = 0

        def check(event, address, value, busy):
            nonlocal cases
            cases += 1
            want = expected(profile, event, address, value, busy)
            for kind, machine in controllers.items():
                machine.submit(context(event, address, value, busy))
                for _ in range(64):
                    machine.step()
                    if machine.ready:
                        break
                if not machine.ready or (machine.accept, machine.bundle) != want:
                    raise AssertionError((profile, kind, event, address, value, busy,
                                          want, machine.ready, machine.accept, machine.bundle))
                totals[kind] += machine.cycles
                if machine.cycles > maximum[kind]:
                    maximum[kind] = machine.cycles
                    witnesses[kind] = dict(event=event, address=address, value=value, busy=busy)

        # Complete event/address classes with extreme/valid/irrelevant data.
        for event in range(8):
            for address in range(256):
                for value in (0, 0x0404, 0x0C0C, 0xFFFF):
                    for busy in (0, 1):
                        check(event, address, value, busy)
        # Every candidate configuration word at both captured busy values.
        if profile == "sensor":
            for value in range(65536):
                for busy in (0, 1):
                    check(WRITE, 1, value, busy)
        if max(maximum.values()) > 100:
            raise AssertionError("a controller exceeds the frozen eligibility deadline")
        reports[profile] = dict(cases=cases, maximum_prepare_clocks=maximum,
                                worst_case_inputs=witnesses, executed_fetch_cycles=totals,
                                eligibility_budget=100,
                                eligibility_margin={k: 100 - v for k, v in maximum.items()},
                                accounting={k: m.accounting for k, m in controllers.items()})
    return reports


def inventory():
    """Explicit architecture budget, not mapped or optimized flop counts."""
    common = dict(
        action_memory_capacity=8 * 128,
        data_registers=8 * 16,
        timer_reload=19, timer_countdown=19, timer_bundle_selector=3, start_timer_config=1,
        output_lookup_config=32,
        fifo_storage=8 * 16, fifo_head=3, fifo_tail=3, fifo_count=4,
        fifo_overflow=1, fifo_reserved_head_valid=1,
        response_register=16, pending_input_word=16, serial_pending=1,
    )
    # Both frontends coexist in this conservative budget. The models select
    # one while stopped; these fields are not assumed to disappear per profile.
    framing = dict(
        mode=1, i2c_address=7, i2c_pointer_values=16, i2c_writable_pointer_bitmap=2,
        i2c_input_meta_sync_previous=6, i2c_fsm=4, i2c_pointer=8,
        i2c_receive_byte=8, i2c_receive_bits=4, i2c_receive_kind=3,
        i2c_ack=1, i2c_engine_pending=1, i2c_after_ack=3,
        i2c_write_high=8, i2c_read_word=16, i2c_read_byte=1,
        i2c_send_bits=4, i2c_master_ack=1, i2c_sda_drive=1,
        spi_input_meta_sync_previous=9, spi_fsm=3, spi_drive=1,
        spi_command=8, spi_command_bits=4, spi_read_word=16,
        spi_data_bits=5, spi_address=1, spi_miso_latch=1,
    )
    control = dict(
        rules=dict(program=4 * 64, captured_context=28, selected_bundle_accept_ready=5, active=1),
        scan=dict(program=4 * 64, captured_context=28, selected_bundle_accept_ready=5, active=1, pc=2),
        cpu=dict(program=28 * 16, captured_context=28, selected_bundle_accept_ready=5, active=1,
                 accumulator=16, pc=6, equal=1, immediate_phase=2),
    )
    fixed = sum(common.values()) + sum(framing.values())
    return dict(
        common=common, framing=framing, common_plus_framing_bits=fixed,
        control=control, total_architectural_bits={k: fixed + sum(v.values()) for k, v in control.items()},
        control_program_capacity_bits=dict(rules=256, scan=256, cpu_exact=448, cpu_power_of_two=512),
        common_logic_not_area_measured=[
            "I2C and SPI serialization/state machines and selectable framing",
            "Two action-bundle read paths, three operation lanes per path, source muxes and mask ALUs",
            "Register write arbitration and timer-before-bus collision forwarding",
            "FIFO admission, pointer/count updates, reservation and response capture",
            "19-bit countdown, reload selection, output lookup and raw-CS MISO output-enable mask",
            "Disabled-only setup decoder and serial setup transport; the models load words directly",
        ],
        control_logic_not_area_measured=dict(
            rules="Four parallel 28-bit masked comparisons and priority selection",
            scan="Four-to-one 64-bit instruction fetch mux, one 28-bit masked comparator, two-bit row PC",
            cpu="Instruction fetch/decode, context mux, 16-bit AND/compare, accumulator and PC control"),
        limitations=[
            "Architectural budget is neither mapped flip-flop count nor complete chip area",
            "Reserved instruction bits may be optimized out in RTL and are included in payload capacities",
            "Configuration/registers are loaded while stopped; restarting requires reloading initial state",
            "Loader state, pads, clock/reset distribution, routing, timing closure and power remain unmeasured",
            "The common wire fixtures cover configured I2C/SPI only; new wire protocols and replacement of the existing programmable pin core are not demonstrated",
            "Python clock counters and diagnostic histories are test instrumentation, not hardware state",
        ],
    )


def source_hashes():
    paths = ["experiments/device_behavior.py", "experiments/device_dispatch.py",
             "experiments/device_rule_scan.py", "experiments/device_frontends.py",
             "experiments/device_pin_gate.py", "experiments/device_comparison.py",
             "test/test_device_dispatch.py", "test/test_device_behavior.py",
             "docs/archive/peripherals/programmed-device-contract.md", "docs/archive/peripherals/programmed-device-prior-art.md"]
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}


def validate_pins(pins):
    if pins.get("passed") is not True:
        raise AssertionError("a passing independent-expectation pin report is required")
    required = {"experiments/device_pin_gate.py", "experiments/device_frontends.py",
                "experiments/device_behavior.py", "experiments/device_dispatch.py",
                "experiments/device_rule_scan.py", "experiments/tmp117_reference.py"}
    hashes = pins.get("source_sha256", {})
    if not required <= hashes.keys():
        raise AssertionError("pin report lacks a required implementation/oracle hash")
    for path in required:
        if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != hashes[path]:
            raise AssertionError(f"pin report is stale for {path}")
    summary = pins.get("summary", {})
    maximum = summary.get("max_prepare_cycles", {})
    if (summary.get("dispatcher_instances_per_case") != len(KINDS)
            or set(maximum) != set(KINDS)
            or any(type(v) is not int or not 1 <= v <= 100 for v in maximum.values())
            or summary.get("simulated_clocks_per_dispatcher", 0) < 1):
        raise AssertionError("pin report does not cover all controllers within the deadline")
    for group in ("sensor_lifecycles", "sensor_boundaries", "sensor_negative_controls", "fifo_cases"):
        cases = pins.get(group, [])
        if not cases or len(cases) != summary.get(group):
            raise AssertionError(f"missing or inconsistent {group}")
        for case in cases:
            evidence = case.get("evidence", {})
            if evidence.get("passed") is not True or set(evidence.get("dispatcher_prepare_max", {})) != set(KINDS):
                raise AssertionError(f"incomplete controller evidence in {group}")


def main():
    started = time.perf_counter()
    control = run_control()
    pin_path = ROOT / "results/device_pin_gate.json"
    pins = json.loads(pin_path.read_text())
    validate_pins(pins)
    # Evidence freshness is part of the reproducible gate, not trust in a
    # previous report's passed flag. These deliberate report mutations must fail.
    evidence_controls = {}
    for name in ("stale_scanner", "missing_scanner"):
        changed = copy.deepcopy(pins)
        if name == "stale_scanner":
            changed["source_sha256"]["experiments/device_rule_scan.py"] = "0" * 64
        else:
            del changed["summary"]["max_prepare_cycles"]["scan"]
        try:
            validate_pins(changed)
        except AssertionError as error:
            evidence_controls[name] = str(error)
        else:
            raise AssertionError(f"evidence mutation was not rejected: {name}")
    report = dict(
        passed=True, evidence="Python cycle models only; no new RTL or mapped area",
        control=control, inventory=inventory(),
        images={p: make_program(p).image() for p in ("sensor", "fifo")},
        pin_report=dict(path=str(pin_path.relative_to(ROOT)),
                        sha256=hashlib.sha256(pin_path.read_bytes()).hexdigest(),
                        summary=pins["summary"]),
        decision=dict(
            disposition="stop_parallel_rule_representation_before_RTL",
            reason="The ordinary sequential scanner uses the same 256 program bits and meets the 100-clock deadline in at most four clocks on both workloads",
            unproved="Neither total mapped area nor original advantage was established",
            preserved="Reusable workload, executable images and adversarial regression tests; production chip unchanged",
        ),
        source_sha256=source_hashes(), seconds=round(time.perf_counter() - started, 3),
        evidence_mutation_controls=evidence_controls,
    )
    target = ROOT / "results/device_comparison.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(passed=True, cases={p: r["cases"] for p, r in control.items()},
                          maximum_cycles={p: r["maximum_prepare_clocks"] for p, r in control.items()},
                          decision=report["decision"]["disposition"], report=str(target)), indent=2))


if __name__ == "__main__":
    main()
