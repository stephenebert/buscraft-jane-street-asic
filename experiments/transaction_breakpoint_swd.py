#!/usr/bin/env python3
"""Executable SWD wire-cost model, not an STM32 hardware measurement.

Normal loading and power-up happen before the I2C hold. All timestamps count
SWCLK periods; each period contains a falling and a rising edge. See the paired
document for the deliberately narrow target and timing assumptions.
"""

import argparse
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional


DP_IDCODE = DP_ABORT = 0x0
DP_CTRL_STAT, DP_SELECT, DP_RDBUFF = 0x4, 0x8, 0xC
AP_CSW, AP_TAR, AP_DRW = 0x0, 0x4, 0xC
CSW_WORD_NO_INCREMENT = 0x23000002
POWER_REQ, POWER_ACK = 0x50000000, 0xA0000000
DHCSR, DBGKEY = 0xE000EDF0, 0xA05F0000
C_DEBUGEN, C_HALT, S_HALT = 1, 2, 1 << 17
RAM_ADDRESS, RAM_VALUE = 0x20000000, 0x51A7C0DE
ACK = {"OK": 1, "WAIT": 2, "FAULT": 4, "PROTOCOL": 7}
CMSIS_DAP_COMMIT = "12636590eec66fae2d1bba4518749426ad5a4595"
PYOCD_COMMIT = "d1974ffdd16369148ba678478fa85886282d09b1"


def bits(value, count):
    """Wire order, least significant bit first."""
    return [(value >> i) & 1 for i in range(count)]


def parity(value):
    return bin(value & 0xFFFFFFFF).count("1") & 1


def request_header(ap, read, address):
    if address not in (0, 4, 8, 12):
        raise ValueError("SWD requests carry only A[3:2]")
    payload = int(bool(ap)) | (int(bool(read)) << 1) | address
    return 1 | (payload << 1) | (parity(payload) << 5) | 0x80


def wire_segments(ap, read, address, ack, data=0, idle_cycles=1,
                  corrupt_parity=False):
    """One turnaround cycle, ORUNDETECT=0, no WAIT/FAULT data phase.

    owner is host, target, or neither. Turnaround is not a driven dummy bit.
    The idle-high parking value after a transfer adds no clock by itself.
    """
    def segment(name, owner, values):
        return {"name": name, "owner": owner, "bits": values,
                "cycles": len(values)}
    result = [segment("request", "host", bits(request_header(ap, read, address), 8)),
              segment("turnaround_to_target", "neither", [None]),
              segment("ack", "target", bits(ack, 3))]
    turn = segment("turnaround_to_host", "neither", [None])
    if ack == ACK["OK"]:
        payload = bits(data, 32) + [parity(data) ^ int(corrupt_parity)]
        if read:
            result += [segment("read_data_and_parity", "target", payload), turn]
        else:
            result += [turn, segment("write_data_and_parity", "host", payload)]
        if idle_cycles:
            result.append(segment("idle", "host", [0] * idle_cycles))
    elif ack in (ACK["WAIT"], ACK["FAULT"]):
        result.append(turn)
    else:
        # CMSIS-DAP backs off turnaround+33 clocks after an invalid ACK.
        result.append(segment("protocol_error_backoff", "neither", [None] * 34))
    return result


@dataclass
class Target:
    """Declared ADIv5 DP/AP0 and Cortex-M3 subset with asynchronous completion.

    Model RAM is a firmware-provided immutable word. No peripheral, instruction,
    DMA, reset, analog pad or metastability behavior is implied by this model.
    """
    ram_address: int = RAM_ADDRESS
    ram_value: int = RAM_VALUE
    power_latency: int = 20
    bus_latency: int = 1
    halt_latency: int = 80
    resume_latency: int = 20
    refuse_power: bool = False
    refuse_halt: bool = False
    refuse_resume: bool = False
    now: int = 0
    ctrl: int = 0
    select: int = 0
    csw: int = 0
    tar: int = 0
    rdbuff: int = 0xDEADBEEF
    debug_enabled: bool = False
    halted: bool = False
    halt_requested: bool = False
    sticky: bool = False
    write_data_error: bool = False
    synchronized: bool = True
    need_idcode: bool = True
    power_ready: Optional[int] = None
    pending: Optional[tuple] = None
    core_event: Optional[tuple] = None
    events: List[dict] = field(default_factory=list)

    def advance(self, until):
        assert until >= self.now
        while True:
            due = []
            if self.pending is not None and self.pending[0] <= until:
                due.append((self.pending[0], "bus"))
            if self.core_event is not None and self.core_event[0] <= until:
                due.append((self.core_event[0], "core"))
            if not due:
                break
            when, kind = min(due)
            self.now = when
            if kind == "core":
                _, self.halted = self.core_event
                self.core_event = None
                self.events.append({"event": "core_halted" if self.halted else "core_resumed",
                                    "clock": when})
            else:
                _, operation, address, value = self.pending
                self.pending = None
                if operation == "read":
                    self.rdbuff = self.memory_read(address)
                else:
                    self.memory_write(address, value)
        self.now = until

    def memory_read(self, address):
        if address == DHCSR:
            return int(self.debug_enabled) | (C_HALT if self.halt_requested else 0) | (S_HALT if self.halted else 0)
        if address == self.ram_address:
            self.events.append({"event": "ram_sample", "clock": self.now,
                                "address": address, "value": self.ram_value,
                                "core_halted": self.halted})
            return self.ram_value
        self.sticky = True
        return 0

    def memory_write(self, address, value):
        if address != DHCSR:
            self.sticky = True
            return
        if value & 0xFFFF0000 != DBGKEY:
            return  # Wrong debug key does not update the control bits.
        self.debug_enabled = bool(value & C_DEBUGEN)
        self.halt_requested = bool(value & C_HALT)
        self.core_event = None
        if self.halt_requested and self.debug_enabled:
            self.events.append({"event": "halt_request_reaches_core", "clock": self.now})
            if not self.refuse_halt:
                self.core_event = (self.now + self.halt_latency, True)
        elif self.halted:
            self.events.append({"event": "resume_request_reaches_core", "clock": self.now})
            if not self.refuse_resume:
                self.core_event = (self.now + self.resume_latency, False)

    def access(self, ap, read, address, value, start, injected):
        """ACK at request+turnaround+ACK end; writes commit after data parity.

        An AP read returns the previous posted result and schedules a new read.
        RDBUFF waits for that read. AP DRW writes are posted and RDBUFF is the
        explicit completion/error barrier. Bus latency is an input assumption.
        """
        self.advance(start + 12)
        if not self.synchronized:
            return ACK["PROTOCOL"], 0
        if injected in ("WAIT", "FAULT", "PROTOCOL"):
            if injected == "FAULT":
                self.sticky = True
            if injected == "PROTOCOL":
                self.synchronized = False
            return ACK[injected], 0
        if self.need_idcode and not (not ap and read and address == DP_IDCODE):
            return ACK["PROTOCOL"], 0
        if (self.sticky or self.write_data_error) and (ap or (read and address == DP_RDBUFF)):
            return ACK["FAULT"], 0
        if self.pending is not None and (ap or (read and address == DP_RDBUFF)):
            return ACK["WAIT"], 0
        if ap:
            if self.power_ready is None or self.now < self.power_ready or self.refuse_power:
                return ACK["WAIT"], 0
            if self.select != 0:
                self.sticky = True
                return ACK["FAULT"], 0
            if read:
                old = self.rdbuff
                if address == AP_DRW and self.csw & 0x37 == 2:
                    self.pending = (self.now + self.bus_latency, "read", self.tar, 0)
                elif address == AP_CSW:
                    self.rdbuff = self.csw | 0x40
                else:
                    self.sticky = True
                return ACK["OK"], old
            # AP register writes cannot act before their data has arrived.
            self.advance(start + 46)
            if injected == "WRITE_PARITY":
                self.write_data_error = True
            elif address == AP_CSW:
                self.csw = value
            elif address == AP_TAR:
                self.tar = value
            elif address == AP_DRW and self.csw & 0x37 == 2:
                self.pending = (self.now + self.bus_latency, "write", self.tar, value)
            else:
                self.sticky = True
            return ACK["OK"], 0
        if read:
            if address == DP_IDCODE:
                self.need_idcode = False
                return ACK["OK"], 0x1BA01477
            if address == DP_CTRL_STAT:
                ready = self.power_ready is not None and self.now >= self.power_ready and not self.refuse_power
                return ACK["OK"], self.ctrl | (POWER_ACK if ready else 0) | (0x20 if self.sticky else 0) | (0x80 if self.write_data_error else 0)
            if address == DP_RDBUFF:
                return ACK["OK"], self.rdbuff
            return ACK["PROTOCOL"], 0
        self.advance(start + 46)
        if injected == "WRITE_PARITY":
            self.write_data_error = True
        elif address == DP_ABORT:
            if value & 4:
                self.sticky = False
            if value & 8:
                self.write_data_error = False
            if value & 1:
                self.pending = None
        elif address == DP_CTRL_STAT:
            self.ctrl = value
            self.power_ready = self.now + self.power_latency if value & POWER_REQ == POWER_REQ else None
        elif address == DP_SELECT:
            self.select = value
        return ACK["OK"], 0


class SessionError(Exception):
    pass


class Session:
    def __init__(self, target, faults, idle_cycles, retries, prearm_limit,
                 hold_limit, cleanup_reserve):
        self.target, self.idle_cycles, self.retries = target, idle_cycles, retries
        self.faults = {k: list(v) if not isinstance(v, str) else [v] for k, v in (faults or {}).items()}
        self.trace = []
        self.clock = 0
        self.phase, self.phase_start = "prearm", 0
        self.limit = prearm_limit
        self.hold_limit, self.cleanup_reserve = hold_limit, cleanup_reserve

    def sequence(self, label, data, count):
        if self.clock + count > self.limit:
            raise SessionError("deadline")
        self.trace.append({"kind": "sequence", "phase": self.phase, "label": label,
                           "clock_start": self.clock, "clock_end": self.clock + count,
                           "cycles": count, "edges": count * 2,
                           "segments": [{"name": label, "owner": "host", "bits": bits(data, count), "cycles": count}]})
        self.clock += count
        self.target.advance(self.clock)
        if count >= 50 and data == (1 << count) - 1:
            self.target.synchronized = True
            self.target.need_idcode = True

    def transfer(self, label, ap=False, read=False, address=0, data=0):
        full_label = self.phase + "." + label
        for attempt in range(self.retries + 1):
            # Reserve the longest possible wire response before starting a frame.
            if self.clock + 46 + self.idle_cycles > self.limit:
                raise SessionError("deadline")
            queue = self.faults.get(full_label, self.faults.get("*", []))
            injected = queue.pop(0) if queue else "OK"
            if injected not in ("OK", "WAIT", "FAULT", "PARITY", "WRITE_PARITY", "PROTOCOL"):
                raise ValueError("unknown injected response: " + injected)
            if injected == "PARITY" and not read or injected == "WRITE_PARITY" and read:
                raise ValueError("parity fault direction mismatch")
            start = self.clock
            ack, observed = self.target.access(ap, read, address, data, start, injected)
            payload = observed if read else data
            corrupt = injected in ("PARITY", "WRITE_PARITY") and ack == ACK["OK"]
            segments = wire_segments(ap, read, address, ack, payload, self.idle_cycles, corrupt)
            cycles = sum(s["cycles"] for s in segments)
            self.clock += cycles
            self.target.advance(self.clock)
            status = "PARITY" if injected == "PARITY" and ack == ACK["OK"] else next(k for k, v in ACK.items() if v == ack)
            self.trace.append({"kind": "transfer", "phase": self.phase, "label": full_label,
                               "attempt": attempt, "ap": ap, "read": read, "address": address,
                               "header": request_header(ap, read, address), "ack": ack,
                               "status": status, "data": payload, "parity_ok": not corrupt,
                               "clock_start": start, "clock_end": self.clock,
                               "phase_clock_start": start - self.phase_start,
                               "phase_clock_end": self.clock - self.phase_start,
                               "data_complete_clock": start + (45 if read else 46) if ack == 1 else None,
                               "cycles": cycles, "edges": cycles * 2, "segments": segments})
            if status == "WAIT":
                continue
            if status != "OK":
                raise SessionError(status.lower() + ":" + full_label)
            return observed
        raise SessionError("wait_exhausted:" + full_label)

    def write_word(self, label, address, value, tar_ready=False):
        if not tar_ready:
            self.transfer(label + ".tar", ap=True, address=AP_TAR, data=address)
        self.transfer(label + ".write", ap=True, address=AP_DRW, data=value)
        self.transfer(label + ".barrier", read=True, address=DP_RDBUFF)

    def read_word(self, label, address):
        self.transfer(label + ".tar", ap=True, address=AP_TAR, data=address)
        self.transfer(label + ".posted", ap=True, read=True, address=AP_DRW)
        return self.transfer(label + ".result", read=True, address=DP_RDBUFF)

    def poll_halt(self, desired, count, label):
        for i in range(count):
            value = self.read_word(label + str(i), DHCSR)
            if bool(value & S_HALT) == desired and bool(value & C_DEBUGEN):
                return self.clock
        raise SessionError("halt_poll_exhausted" if desired else "resume_poll_exhausted")


def run_session(*, faults=None, swclk_hz=1_000_000, deadline_cycles=5000,
                cleanup_reserve=1000, prearm_deadline_cycles=20000,
                idle_cycles=1, retries=3, poll_limit=8, ram_address=RAM_ADDRESS,
                ram_value=RAM_VALUE, halt_latency=80, resume_latency=20,
                bus_latency=1, power_latency=20, refuse_power=False,
                refuse_halt=False, refuse_resume=False):
    """Run setup, then one hold/halt/read/resume session against the model.

    Faults map exact trace labels to outcome lists, consumed on successive
    attempts. Fatal errors trigger bounded best-effort cleanup; the release
    request fits the wire-clock budget. Physical release needs executor and
    output-delay allowance. Release does not prove that the CPU resumed.
    No host packet/CPU overhead is included in these wire-clock counts.
    """
    if swclk_hz <= 0 or idle_cycles < 0 or retries < 0 or poll_limit < 1:
        raise ValueError("invalid timing/retry configuration")
    if not 0 <= cleanup_reserve < deadline_cycles or prearm_deadline_cycles < 126:
        raise ValueError("invalid deadlines")
    if ram_address & 3 or not 0x20000000 <= ram_address <= 0x20004FFC:
        raise ValueError("RAM word must fit STM32F103C8 20 KiB SRAM")
    if min(halt_latency, resume_latency, bus_latency, power_latency) < 0:
        raise ValueError("negative target latency")
    if not 0 <= ram_value <= 0xFFFFFFFF:
        raise ValueError("RAM value must be a 32-bit word")
    t = Target(ram_address, ram_value, power_latency, bus_latency, halt_latency,
               resume_latency, refuse_power, refuse_halt, refuse_resume)
    s = Session(t, faults, idle_cycles, retries, prearm_deadline_cycles,
                deadline_cycles, cleanup_reserve)
    error = cleanup_error = None
    armed = halt_confirmed = resume_confirmed = False
    captured = None
    halt_confirmation = resume_confirmation = None
    try:
        s.sequence("line_reset_before_select", (1 << 51) - 1, 51)
        s.sequence("jtag_to_swd", 0xE79E, 16)
        s.sequence("line_reset_after_select", (1 << 51) - 1, 51)
        s.sequence("initial_idle", 0, 8)
        identity = s.transfer("idcode", read=True, address=DP_IDCODE)
        if identity != 0x1BA01477:
            raise SessionError("unexpected_model_dp_id")
        s.transfer("clear_sticky", address=DP_ABORT, data=0x1E)
        s.transfer("select_ap0", address=DP_SELECT, data=0)
        s.transfer("power_request", address=DP_CTRL_STAT, data=POWER_REQ)
        for i in range(poll_limit):
            if s.transfer("power_poll" + str(i), read=True, address=DP_CTRL_STAT) & POWER_ACK == POWER_ACK:
                break
        else:
            raise SessionError("power_poll_exhausted")
        s.transfer("csw_word", ap=True, address=AP_CSW, data=CSW_WORD_NO_INCREMENT)
        s.write_word("debug_enable", DHCSR, DBGKEY | C_DEBUGEN)
        s.poll_halt(False, poll_limit, "running_poll")
        s.transfer("park_tar_dhcsr", ap=True, address=AP_TAR, data=DHCSR)
        armed = True
    except SessionError as exc:
        error = "prearm:" + str(exc)
    prearm_end = s.clock
    if armed:
        s.phase, s.phase_start = "hold", s.clock
        hard_limit = s.clock + deadline_cycles
        s.limit = hard_limit - cleanup_reserve
        try:
            s.write_word("halt", DHCSR, DBGKEY | C_DEBUGEN | C_HALT, tar_ready=True)
            halt_confirmation = s.poll_halt(True, poll_limit, "halt_poll")
            halt_confirmed = True
            captured = s.read_word("ram", ram_address)
            if captured != ram_value:
                raise SessionError("ram_mismatch")
            s.write_word("resume", DHCSR, DBGKEY | C_DEBUGEN)
            resume_confirmation = s.poll_halt(False, poll_limit, "resume_poll")
            resume_confirmed = True
        except SessionError as exc:
            error = str(exc)
            s.limit = hard_limit
            try:
                if error.startswith("protocol:"):
                    s.sequence("recovery_line_reset", (1 << 51) - 1, 51)
                    s.sequence("recovery_idle", 0, 8)
                    s.transfer("cleanup.idcode", read=True, address=DP_IDCODE)
                # DAPABORT plus sticky clears; never silently retry the snapshot.
                s.transfer("cleanup.abort", address=DP_ABORT, data=0x1F)
                s.write_word("cleanup.resume", DHCSR, DBGKEY | C_DEBUGEN)
                resume_confirmation = s.poll_halt(False, poll_limit, "cleanup.resume_poll")
                resume_confirmed = True
            except SessionError as cleanup_exc:
                cleanup_error = str(cleanup_exc)
        # On failure release promptly after cleanup, rather than consume remaining
        # hold time. No new frame is started unless its worst-case size fits.
        assert s.clock <= hard_limit
    hold_end = s.clock

    def summary(phase, cycles):
        records = [x for x in s.trace if x["phase"] == phase]
        return {"cycles": cycles, "edges": 2 * cycles, "seconds": cycles / swclk_hz,
                "transfers": sum(x["kind"] == "transfer" for x in records),
                "wait_responses": sum(x.get("status") == "WAIT" for x in records)}

    def first_event(name):
        matches = [e["clock"] - prearm_end for e in t.events if e["event"] == name and e["clock"] >= prearm_end]
        return matches[0] if matches else None

    halt_writes = [x for x in s.trace if x["label"] == "hold.halt.write" and x.get("ack") == 1]
    return {"model": "STM32F103C8 Cortex-M3 ADIv5 DP/AP0 subset; simulated only",
            "swclk_hz": swclk_hz, "idle_cycles": idle_cycles,
            "prearm": summary("prearm", prearm_end),
            "hold": summary("hold", hold_end - prearm_end),
            "deadline_cycles": deadline_cycles, "armed": armed,
            "halt_confirmed": halt_confirmed, "resume_confirmed": resume_confirmed,
            "ram_address": ram_address, "ram_value": captured,
            "halt_write_complete_cycle": halt_writes[0]["data_complete_clock"] - prearm_end if halt_writes else None,
            "halt_confirmed_cycle": halt_confirmation - prearm_end if halt_confirmation is not None else None,
            "resume_confirmed_cycle": resume_confirmation - prearm_end if resume_confirmation is not None else None,
            "model_core_halted_cycle": first_event("core_halted"),
            "model_ram_sample_cycle": first_event("ram_sample"),
            "release_cycle": hold_end - prearm_end if armed else 0,
            "release_reason": "success" if armed and error is None else "failure",
            "error": error, "cleanup_error": cleanup_error,
            "cpu_may_remain_halted": armed and not resume_confirmed,
            "model_core_halted_at_release": t.halted,
            "trace": s.trace, "target_events": t.events}


def self_test():
    """Focused checks of protocol accounting and failure semantics."""
    assert request_header(False, True, 0) == 0xA5
    assert request_header(False, False, 0) == 0x81
    assert request_header(True, False, AP_CSW) == 0xA3
    assert request_header(True, False, AP_TAR) == 0x8B
    assert request_header(True, True, AP_DRW) == 0x9F
    assert request_header(False, True, DP_RDBUFF) == 0xBD
    for read in (False, True):
        assert sum(x["cycles"] for x in wire_segments(True, read, 12, 1)) == 47
        assert sum(x["cycles"] for x in wire_segments(True, read, 12, 2)) == 13
        assert sum(x["cycles"] for x in wire_segments(True, read, 12, 4)) == 13
        assert sum(x["cycles"] for x in wire_segments(True, read, 12, 7)) == 46
    clean = run_session()
    assert clean["release_reason"] == "success" and clean["ram_value"] == RAM_VALUE
    assert clean["halt_write_complete_cycle"] == 46
    assert clean["model_core_halted_cycle"] <= clean["halt_confirmed_cycle"] < clean["model_ram_sample_cycle"]
    assert clean["resume_confirmed"] and not clean["model_core_halted_at_release"]
    assert clean["prearm"]["cycles"] == 126 + clean["prearm"]["transfers"] * 47
    ram_posted = next(x for x in clean["trace"] if x["label"] == "hold.ram.posted")
    assert ram_posted["data"] != RAM_VALUE  # Stale AP read is not the result.
    cases = {
        "clean": clean,
        "two_waits": run_session(faults={"hold.halt.write": ["WAIT", "WAIT"]}),
        "read_parity": run_session(faults={"hold.ram.result": ["PARITY"]}),
        "write_parity": run_session(faults={"hold.halt.write": ["WRITE_PARITY"]}),
        "fault": run_session(faults={"hold.ram.posted": ["FAULT"]}),
        "bad_ack": run_session(faults={"hold.ram.posted": ["PROTOCOL"]}),
        "wait_exhausted": run_session(faults={"hold.halt.write": ["WAIT"] * 4}),
        "halt_refused": run_session(refuse_halt=True),
        "resume_refused": run_session(refuse_resume=True),
        "power_refused": run_session(refuse_power=True),
        "short_deadline": run_session(deadline_cycles=100, cleanup_reserve=47),
        "slow_halt": run_session(halt_latency=400),
        "slow_ap": run_session(bus_latency=100),
        "slow_ap_with_retries": run_session(bus_latency=100, retries=8),
    }
    successful = {"clean", "two_waits", "slow_halt", "slow_ap_with_retries"}
    expected_errors = {
        "read_parity": "parity:hold.ram.result",
        "write_parity": "fault:hold.halt.barrier",
        "fault": "fault:hold.ram.posted",
        "bad_ack": "protocol:hold.ram.posted",
        "wait_exhausted": "wait_exhausted:hold.halt.write",
        "halt_refused": "halt_poll_exhausted",
        "resume_refused": "resume_poll_exhausted",
        "power_refused": "prearm:power_poll_exhausted",
        "short_deadline": "deadline",
        "slow_ap": "prearm:wait_exhausted:prearm.debug_enable.barrier",
    }
    for name, result in cases.items():
        assert result["release_reason"] == ("success" if name in successful else "failure"), name
        assert result["error"] == expected_errors.get(name), name
        if name in successful:
            assert result["halt_confirmed"] and result["resume_confirmed"] and result["ram_value"] == RAM_VALUE
        if name not in ("resume_refused", "power_refused", "short_deadline", "slow_ap"):
            assert result["resume_confirmed"] and not result["cpu_may_remain_halted"], name
        if name in ("power_refused", "slow_ap"):
            assert not result["armed"] and result["hold"]["cycles"] == 0, name
    assert cases["two_waits"]["hold"]["cycles"] == clean["hold"]["cycles"] + 26
    assert cases["read_parity"]["ram_value"] is None
    assert not cases["write_parity"]["halt_confirmed"]
    assert cases["fault"]["resume_confirmed"]
    assert cases["resume_refused"]["cpu_may_remain_halted"]
    assert cases["resume_refused"]["model_core_halted_at_release"]
    assert not cases["power_refused"]["armed"] and cases["power_refused"]["hold"]["cycles"] == 0
    assert cases["slow_halt"]["hold"]["cycles"] > clean["hold"]["cycles"]
    assert cases["slow_ap_with_retries"]["hold"]["wait_responses"] > 0
    assert any(x["label"] == "recovery_line_reset" for x in cases["bad_ack"]["trace"])
    for result in cases.values():
        assert result["release_cycle"] <= result["deadline_cycles"]
        assert sum(x["cycles"] for x in result["trace"]) == result["prearm"]["cycles"] + result["hold"]["cycles"]
        for item in result["trace"]:
            assert item["cycles"] == sum(x["cycles"] for x in item["segments"])
    return {name: {key: result[key] for key in ("prearm", "hold", "release_reason", "error", "resume_confirmed")}
            for name, result in cases.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    result = self_test() if args.self_test else run_session()
    if not args.trace and not args.self_test:
        result.pop("trace")
        result.pop("target_events")
    print(json.dumps(result, indent=2))
