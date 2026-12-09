#!/usr/bin/env python3
"""Bounded digital comparison for the transaction-breakpoint research gate.

Interprets the literal PIO source independently of its assembler. The I2C peer
models a controller that waits for resolved SCL high, not a captured waveform
that would keep advancing while held. This is not RP2040 RTL or STM32 silicon.
"""
from pathlib import Path
import argparse
import hashlib
import json
if __package__:
    from .transaction_breakpoint_swd import run_session, self_test as swd_self_test
else:
    from transaction_breakpoint_swd import run_session, self_test as swd_self_test

ROOT = Path(__file__).resolve().parents[1]
MASK = (1 << 32) - 1
TICK_NS = 50


def load_program():
    source = ROOT / "experiments/transaction_breakpoint.pio"
    instructions, labels = [], {}
    for raw in source.read_text().splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line or line.startswith("."):
            continue
        if line.endswith(":"):
            labels[line[:-1]] = len(instructions)
        else:
            instructions.append(line.replace(",", " ").split())
    return instructions, labels, hashlib.sha256(source.read_bytes()).hexdigest()


class Pio:
    """Only the ordinary instructions actually present in the checked source."""
    def __init__(self, address, byte_count):
        self.code, self.labels, self.sha256 = load_program()
        self.pc = self.x = self.y = self.isr = self.osr = 0
        self.tx = [((byte_count - 1) << 8) | (address << 1)]
        self.oe = False
        self.irq = set()
        self.irq_wait = None
        # Two synchronizer stages plus the documented PIO input register.
        self.input_pipe = [3, 3, 3]
        self.executed = 0

    def step(self, raw_pins):
        pins = self.input_pipe[-1]
        self.input_pipe = [raw_pins] + self.input_pipe[:-1]
        op, *args = self.code[self.pc]
        next_pc = self.pc + 1
        if op == "pull":
            if not self.tx:
                return
            self.osr = self.tx.pop(0)
        elif op == "out":
            target, count = args[0], int(args[1])
            setattr(self, target, self.osr & ((1 << count) - 1))
            self.osr >>= count
        elif op == "wait":
            value, kind, pin = int(args[0]), args[1], int(args[2])
            assert kind == "pin"
            if ((pins >> pin) & 1) != value:
                return
        elif op == "set":
            target, value = args[0], int(args[1])
            if target == "pindirs":
                assert value in (0, 1)
                self.oe = bool(value)
            else:
                setattr(self, target, value)
        elif op == "mov":
            setattr(self, args[0], 0 if args[1] == "null" else getattr(self, args[1]))
        elif op == "in":
            assert args == ["pins", "1"]
            self.isr = ((self.isr << 1) | (pins & 1)) & MASK
        elif op == "jmp":
            take = True
            if len(args) == 2:
                condition = args[0]
                if condition in ("x--", "y--"):
                    reg = condition[0]
                    old = getattr(self, reg)
                    take = old != 0
                    setattr(self, reg, (old - 1) & MASK)
                elif condition == "x!=y":
                    take = self.x != self.y
                elif condition == "pin":
                    take = bool(pins & 2)
                else:
                    raise ValueError(condition)
            if take:
                next_pc = self.labels[args[-1]]
        elif op == "irq":
            number = int(args[-1])
            if args[0] == "wait":
                if self.irq_wait is None:
                    self.irq.add(number)
                    self.irq_wait = number
                    return
                if number in self.irq:
                    return
                self.irq_wait = None
            else:
                self.irq.add(number)
        else:
            raise ValueError(op)
        self.pc = next_pc
        self.executed += 1


class I2cPeer:
    """One uninterrupted address+write transaction, target ACKs every byte."""
    def __init__(self, address, data, phase_ns, low_ns, high_ns):
        self.bits = []
        for byte in [address << 1] + list(data):
            self.bits.extend((byte >> bit) & 1 for bit in range(7, -1, -1))
            self.bits.append(0)  # Model the target's open-drain ACK.
        self.low_ns, self.high_ns = low_ns, high_ns
        self.start_stop_ns = 4000 if low_ns + high_ns >= 10_000 else 600
        self.next_ns = 1000 + phase_ns
        self.state = "idle"
        self.sda = 1
        self.release_scl = True
        self.index = 0
        self.rises, self.falls, self.samples = [], [], []
        self.done = False

    def raw(self, held):
        return self.sda | ((self.release_scl and not held) << 1)

    def rise(self, now):
        self.rises.append(now)
        self.samples.append(self.sda)
        self.state = "high"
        self.next_ns = now + self.high_ns

    def advance(self, now, held):
        if self.state == "wait_high" and not held:
            self.rise(now)
        if self.state == "stop_wait_high" and not held:
            self.state, self.next_ns = "stop_high", now + self.start_stop_ns
        while self.next_ns is not None and self.next_ns <= now:
            at = self.next_ns
            if self.state == "idle":
                self.sda = 0
                self.state, self.next_ns = "start", at + self.start_stop_ns
            elif self.state == "start":
                self.release_scl = False
                self.sda = self.bits[0]
                self.state, self.next_ns = "low", at + self.low_ns
            elif self.state == "low":
                self.release_scl = True
                if held:
                    self.state, self.next_ns = "wait_high", None
                else:
                    self.rise(at)
            elif self.state == "high":
                self.release_scl = False
                self.falls.append(at)
                self.index += 1
                if self.index == len(self.bits):
                    self.sda = 0
                    self.state, self.next_ns = "stop_low", at + self.low_ns
                else:
                    self.sda = self.bits[self.index]
                    self.state, self.next_ns = "low", at + self.low_ns
            elif self.state == "stop_low":
                self.release_scl = True
                self.state = "stop_wait_high" if held else "stop_high"
                self.next_ns = None if held else at + self.start_stop_ns
            elif self.state == "stop_high":
                self.sda, self.done, self.next_ns = 1, True, None
            else:
                raise AssertionError(self.state)


def run_bus(address=0x44, watched_address=None, count=2, phase_ns=0,
            low_ns=1300, high_ns=1200, hold_ns=10_000, clamp=True,
            confirmation_ns=None, mutate_early_hold=False):
    if watched_address is None:
        watched_address = address
    pio = Pio(watched_address, count)
    if mutate_early_hold:
        # Deliberately broken code: drive SCL low before awaiting eighth fall.
        pio.code[22] = ["set", "pindirs", "1"]
    payload = [0xA5, 0x3C, 0x81, 0x7E]
    peer = I2cPeer(address, payload, phase_ns, low_ns, high_ns)
    held = False
    asserted_at = released_at = irq_at = None
    rising_at_hold = None
    last_low = None
    observed_at_confirmation = None
    # Independent pin observer, separate from the peer's own transmit bookkeeping.
    previous_raw = 3
    wire_bytes, wire_bits = [], []
    wire_active = False
    starts = stops = 0
    stop_after = hold_ns + 2_000_000
    for now in range(0, stop_after, TICK_NS):
        # Output mapping adds one full tick after the instruction requests OE.
        new_held = pio.oe and clamp
        peer.advance(now, held)
        if pio.oe and irq_at is None and 0 in pio.irq:
            # Executor observes the IRQ one tick after Pio.step asserted it.
            irq_at = now
        if new_held != held:
            if new_held:
                assert not (peer.raw(held) & 2), "Hold created a falling edge"
                asserted_at = now
                last_low = peer.falls[-1]
                rising_at_hold = len(peer.rises)
            else:
                released_at = now
            held = new_held
            peer.advance(now, held)
        if irq_at is not None and now >= irq_at + hold_ns:
            pio.irq.discard(0)
        if (irq_at is not None and confirmation_ns is not None
                and observed_at_confirmation is None
                and now >= irq_at + confirmation_ns):
            observed_at_confirmation = len(peer.rises)
        raw = peer.raw(held)
        both_scl_high = bool(previous_raw & raw & 2)
        if both_scl_high and previous_raw & 1 and not raw & 1:
            assert not wire_active, "Unexpected repeated START"
            starts += 1
            wire_active = True
            wire_bits = []
        elif both_scl_high and not previous_raw & 1 and raw & 1:
            assert wire_active, "STOP without START"
            stops += 1
            wire_active = False
            # The SCL rise preparing STOP can look like the first next data bit.
            assert len(wire_bits) <= 1
            wire_bits = []
        elif not previous_raw & 2 and raw & 2 and wire_active:
            wire_bits.append(raw & 1)
            if len(wire_bits) == 9:
                byte = 0
                for bit in wire_bits[:8]:
                    byte = (byte << 1) | bit
                assert wire_bits[-1] == 0, "Receiver observed a NACK"
                wire_bytes.append(byte)
                wire_bits = []
        previous_raw = raw
        pio.step(raw)
        if held:
            assert len(peer.rises) == rising_at_hold, "Bus advanced during hold"
        if peer.done and (not clamp or not pio.oe) and (
                watched_address != address or irq_at is not None):
            if confirmation_ns is None or observed_at_confirmation is not None:
                break
    else:
        raise AssertionError("Bounded simulation did not complete")
    assert peer.samples == peer.bits, "Transaction changed across hold/release"
    assert wire_bytes == [address << 1] + payload and not wire_bits
    assert starts == stops == 1 and not wire_active
    assert not held, "SCL remained held"
    if watched_address == address:
        assert irq_at is not None, "Missed breakpoint"
        if clamp:
            assert rising_at_hold == 8 + 9 * count, "Wrong byte boundary"
            assert released_at is not None
    else:
        assert asserted_at is None and 1 in pio.irq
    return {
        "irq_observed_ns": irq_at,
        "assert_scl_ns": asserted_at,
        "release_scl_ns": released_at,
        "physical_hold_duration_ns": None if asserted_at is None else released_at-asserted_at,
        "fall_to_hold_ns": None if asserted_at is None else asserted_at-last_low,
        "data_rises_at_hold": rising_at_hold,
        "data_rises_at_halt_confirmation": observed_at_confirmation,
        "data_rises_total": len(peer.rises),
        "transaction_preserved": True,
        "decoded_wire_bytes": wire_bytes,
        "pio_completed_instructions": pio.executed,
    }


def audit_wire(trace):
    """Decode emitted bits independently of the request constructor."""
    def number(sequence):
        return sum(bit << i for i, bit in enumerate(sequence))

    checked = 0
    for item in trace:
        if item["kind"] != "transfer":
            continue
        parts = {part["name"]: part for part in item["segments"]}
        request = parts["request"]["bits"]
        assert len(request) == 8 and request[0] == request[7] == 1
        assert request[6] == 0 and sum(request[1:6]) % 2 == 0
        assert bool(request[1]) == item["ap"]
        assert bool(request[2]) == item["read"]
        assert request[3] * 4 + request[4] * 8 == item["address"]
        assert parts["request"]["owner"] == "host"
        assert parts["ack"]["owner"] == "target"
        ack = number(parts["ack"]["bits"])
        assert ack == item["ack"]
        for part in item["segments"]:
            if part["owner"] == "neither":
                assert all(value is None for value in part["bits"])
        if ack == 1:
            name = "read_data_and_parity" if item["read"] else "write_data_and_parity"
            data = parts[name]["bits"]
            assert len(data) == 33 and number(data[:32]) == item["data"]
            assert (sum(data) % 2 == 0) == item["parity_ok"]
            assert parts[name]["owner"] == ("target" if item["read"] else "host")
            names = [part["name"] for part in item["segments"]]
            turn = names.index("turnaround_to_host")
            assert (turn > names.index(name)) == item["read"]
        elif ack in (2, 4):
            assert item["cycles"] == 13 and len(parts) == 4
        checked += 1
    return checked


def combined_experiment():
    # This immutable RAM word represents the fixture's little-endian TX buffer.
    session = run_session(ram_value=0x7E813CA5)
    assert session["armed"] and session["release_reason"] == "success"
    wire_checked = audit_wire(session["trace"])
    hold_ns = session["hold"]["cycles"] * 1000  # 1 MHz SWCLK, no host overhead.
    confirmed_ns = session["halt_confirmed_cycle"] * 1000
    at_50k = dict(low_ns=10_000, high_ns=10_000, hold_ns=hold_ns,
                  confirmation_ns=confirmed_ns)
    held = run_bus(**at_50k)
    unheld = run_bus(clamp=False, **at_50k)
    assert held["data_rises_at_halt_confirmation"] == 26
    assert unheld["data_rises_at_halt_confirmation"] > 26
    faults = {
        "two_waits": {"faults": {"hold.halt.write": ["WAIT", "WAIT"]}},
        "read_parity": {"faults": {"hold.ram.result": ["PARITY"]}},
        "write_parity": {"faults": {"hold.halt.write": ["WRITE_PARITY"]}},
        "fault": {"faults": {"hold.ram.posted": ["FAULT"]}},
        "bad_ack": {"faults": {"hold.ram.posted": ["PROTOCOL"]}},
        "wait_exhausted": {"faults": {"hold.halt.write": ["WAIT"] * 4}},
        "halt_refused": {"refuse_halt": True},
        "resume_refused": {"refuse_resume": True},
        "short_deadline": {"deadline_cycles": 100, "cleanup_reserve": 47},
        "slow_halt": {"halt_latency": 400},
        "slow_ap": {"bus_latency": 100},
        "slow_ap_with_retries": {"bus_latency": 100, "retries": 8},
        "power_refused": {"refuse_power": True},
    }
    fault_results = {}
    for name, kwargs in faults.items():
        trial = run_session(**kwargs)
        wire_checked += audit_wire(trial["trace"])
        if not trial["armed"]:
            fault_results[name] = {
                "armed": False, "error": trial["error"],
                "hold_requested": False, "swd_release_cycle": 0,
            }
            continue
        bus = run_bus(low_ns=10_000, high_ns=10_000,
                      hold_ns=trial["release_cycle"] * 1000)
        assert bus["release_scl_ns"] is not None
        fault_results[name] = {
            "swd_release_cycle": trial["release_cycle"],
            "swd_deadline_cycles": trial["deadline_cycles"],
            "reason": trial["release_reason"], "error": trial["error"],
            "resume_confirmed": trial["resume_confirmed"],
            "cpu_may_remain_halted": trial["cpu_may_remain_halted"],
            "transaction_preserved_in_autonomous_peer_model": bus["transaction_preserved"],
        }
    compact_trace = [{k: item[k] for k in
                      ("phase", "label", "header", "ack", "data", "cycles", "phase_clock_end")}
                     for item in session["trace"] if item["kind"] == "transfer"]
    return {
        "target_scope": "STM32F103C8-compatible DP/AP register subset, not MCU execution",
        "swd_prearm": session["prearm"], "swd_hold": session["hold"],
        "halt_write_complete_us": session["halt_write_complete_cycle"],
        "model_core_halted_us": session["model_core_halted_cycle"],
        "halt_confirmed_us": session["halt_confirmed_cycle"],
        "ram_sample_us": session["model_ram_sample_cycle"],
        "ram_word_hex": hex(session["ram_value"]),
        "held_50k": held, "unheld_50k": unheld,
        "fault_sessions": fault_results,
        "independently_decoded_swd_transfers": wire_checked,
        "clean_transfer_trace": compact_trace,
        "limits": ["Wire time excludes probe CPU, queuing, and interrupt overhead",
                   "PIO release by an ideal responsive executor, not an independent failsafe",
                   "Immutable RAM word; no atomic snapshot or real driver bug",
                   "Autonomous I2C peer runs even if modeled CPU resume fails"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "results/transaction_breakpoint.json")
    args = parser.parse_args()
    cases = []
    for low, high in [(5000, 5000), (1300, 1200)]:
        for address in (0x10, 0x44, 0x76):
            for count in (1, 2, 3):
                for phase in range(0, 50, 5):
                    cases.append(run_bus(address=address, count=count,
                                         phase_ns=phase, low_ns=low, high_ns=high))
    # Exhaust every integer-ns clock phase for the declared worst tLOW fixture.
    for phase in range(50):
        cases.append(run_bus(count=2, phase_ns=phase, low_ns=1300, high_ns=600))
    rejects = [run_bus(watched_address=addr) for addr in range(128) if addr != 0x44]
    try:
        run_bus(mutate_early_hold=True)
    except AssertionError as error:
        assert str(error) == "Hold created a falling edge", str(error)
        mutation_detected = True
    else:
        raise AssertionError("Unsafe early-hold mutation escaped the checker")
    result = {
        "scope": "Digital model; literal PIO interpreter; no RP2040 RTL or board run",
        "pio_source_sha256": load_program()[2],
        "bus_model_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "swd_model_sha256": hashlib.sha256((ROOT / "experiments/transaction_breakpoint_swd.py").read_bytes()).hexdigest(),
        "pio_instruction_words": len(load_program()[0]),
        "core_hz": 20_000_000,
        "input_pipeline_ticks": 3,
        "output_pipeline_ticks": 1,
        "passing_bus_cases": len(cases),
        "compliant_rate_cases": 180,
        "simultaneous_minimum_low_high_stress_cases": 50,
        "address_reject_cases": len(rejects),
        "fall_to_hold_ns": {"min": min(c["fall_to_hold_ns"] for c in cases),
                            "max": max(c["fall_to_hold_ns"] for c in cases)},
        "all_transactions_preserved": True,
        "early_hold_mutation_detected": mutation_detected,
        "limitations": ["One pre-armed uninterrupted acknowledged write",
                        "No STOP/repeated-START/NACK decoding",
                        "No analog slew, metastability, or timing signoff",
                        "Core-only halt never freezes this autonomous peer"],
    }
    swd_checks = swd_self_test()
    result["swd_protocol_cases"] = len(swd_checks)
    result["combined"] = combined_experiment()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    summary = {k: v for k, v in result.items() if k != "combined"}
    summary["combined"] = {k: v for k, v in result["combined"].items()
                           if k not in ("clean_transfer_trace", "fault_sessions")}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
