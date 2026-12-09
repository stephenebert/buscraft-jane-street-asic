"""Causal, integer-tick I2C fixture with independently filtered endpoints.

This is a bounded behavioral model, not a complete I2C implementation or a
prediction of a particular controller. The controller writes address 0x50 and
one data byte (0x0A), then attempts STOP even on NACK. Its clock generator times
ordinary low/high phases, while its byte counter follows *observed*, filtered
SCL rises. It changes SDA only after observing a generated low phase. The target
receives on filtered rises and holds ACK from its eighth fall through its ninth
fall. Neither endpoint can see the other's state, the raw bus, or the injector.

Both pins at each endpoint have the same stable-level filter threshold. A level
lasting >= threshold ticks is accepted, with filter expiry before a new raw
transition at that tick. Raw pins resolve open-drain pull-low intents; released
pins rise immediately. There is no analogue waveform, metastability, stretching,
arbitration, recovery, or target reset timeout. Initial pins and filters are high.

The optional SCL low pulse begins in the fourth ordinary data high phase. Its
return can be the controller's false fifth rising edge. This skips one data bit
when that controller later updates SDA during its next generated low phase.
The target's eventual ACK is a consequence of its actual received byte and
clock count; no fault-result flag controls its behavior.

Motivation: TI SCPA069, July 2024, Figure 2-1:
https://www.ti.com/lit/pdf/scpa069 . Defaults use thresholds 5 and 7 and a
6-tick pulse. Calling a tick 10 ns is a simulation scale assumption only.
"""

import heapq
import json


PHASE_TICKS = 100
START_TICK = 200
SETTLE_TICKS = 400
MAX_TICKS = 20000
ADDRESS = 0x50
DATA = 0x0A


class _Filter:
    def __init__(self, threshold):
        self.threshold = threshold
        self.raw = [1, 1]
        self.level = [1, 1]
        self.due = [None, None]

    def observe_raw(self, tick, raw):
        for pin, value in enumerate(raw):
            if value != self.raw[pin]:
                self.raw[pin] = value
                self.due[pin] = (
                    tick + self.threshold if value != self.level[pin] else None
                )

    def expire(self, tick):
        before = tuple(self.level)
        for pin in range(2):
            if self.due[pin] == tick:
                self.level[pin] = self.raw[pin]
                self.due[pin] = None
        return before, tuple(self.level)


class _Bus:
    def __init__(self, glitch_width):
        self.tick = 0
        self.serial = 0
        self.queue = []
        self.drives = {
            "controller": [False, False],
            "target": [False, False],
            "injector": [False, False],
        }
        self.raw = (1, 1)
        self.changes = [[0, [1, 1]]]
        self.intents = [{
            "tick": 0, "driver": name, "scl_pull_low": False,
            "sda_pull_low": False, "reason": "initially released",
        } for name in self.drives]
        self.glitch_width = glitch_width
        self.injection = None

    def later(self, tick, callback):
        self.serial += 1
        heapq.heappush(self.queue, (tick, self.serial, callback))

    def drive(self, name, scl=None, sda=None, reason=""):
        drive = self.drives[name]
        updated = [drive[0] if scl is None else bool(scl),
                   drive[1] if sda is None else bool(sda)]
        if updated != drive:
            self.drives[name] = updated
            self.intents.append({
                "tick": self.tick, "driver": name,
                "scl_pull_low": updated[0], "sda_pull_low": updated[1],
                "reason": reason,
            })

    def resolve(self):
        raw = tuple(int(not any(v[pin] for v in self.drives.values()))
                    for pin in range(2))
        if raw != self.raw:
            self.raw = raw
            self.changes.append([self.tick, list(raw)])
            return True
        return False

    def arm_glitch(self, tick):
        if self.glitch_width is None or self.injection is not None:
            return
        start = tick + 30
        end = start + self.glitch_width
        self.injection = {
            "start_tick": start, "end_tick": end,
            "width_ticks": self.glitch_width, "pin": "scl",
            "drive": "pull_low", "trigger": "fourth ordinary data high",
        }
        self.later(start, lambda: self.drive(
            "injector", scl=True, reason="injected SCL low pulse"))
        self.later(end, lambda: self.drive(
            "injector", scl=False, reason="end injected SCL low pulse"))


class _Controller:
    def __init__(self, bus):
        self.bus = bus
        self.phase = "idle"
        self.byte_index = 0
        self.count = 0
        self.sampled = 0
        self.pins = (1, 1)
        self.words = [(ADDRESS << 1), DATA]
        self.events = []
        self.acks = []
        self.done_tick = None
        bus.later(START_TICK, self.start)

    def log(self, event, **values):
        self.events.append(dict(tick=self.bus.tick, event=event,
                                byte_index=self.byte_index, **values))

    def start(self):
        self.bus.drive("controller", sda=True, reason="START")
        self.phase = "start_hold"
        self.log("start_requested")
        self.bus.later(self.bus.tick + PHASE_TICKS, self.pull_clock_low)

    def pull_clock_low(self):
        self.phase = "wait_low"
        self.bus.drive("controller", scl=True, reason="generated SCL low")
        # A long disturbance may already have made the observed clock low.
        # Waiting for another falling edge in that case would deadlock even
        # though the controller has causally observed the required low level.
        if self.pins[0] == 0:
            self.low_observed()

    def release_clock(self):
        self.phase = "wait_high"
        self.bus.drive("controller", scl=False, reason="generated SCL high")

    def low_observed(self):
        if self.count >= 9:
            if self.byte_index == 1:
                self.begin_stop()
                return
            self.byte_index += 1
            self.count = 0
            self.sampled = 0
        self.phase = "low"
        bit = ((self.words[self.byte_index] >> (7 - self.count)) & 1
               if self.count < 8 else 1)
        self.bus.drive("controller", sda=(bit == 0),
                       reason="set data bit" if self.count < 8 else "release for ACK")
        self.bus.later(self.bus.tick + PHASE_TICKS, self.release_clock)

    def begin_stop(self):
        self.phase = "stop_low"
        self.bus.drive("controller", sda=True, reason="STOP setup")
        self.log("stop_requested")
        self.bus.later(self.bus.tick + PHASE_TICKS, self.stop_clock_high)

    def stop_clock_high(self):
        self.phase = "stop_wait_high"
        self.bus.drive("controller", scl=False, reason="STOP SCL release")

    def finish_stop(self):
        self.bus.drive("controller", sda=False, reason="STOP SDA release")
        self.phase = "done"
        self.done_tick = self.bus.tick
        self.log("stop_release_attempted")

    def observe(self, old, new):
        self.pins = new
        rising = old[0] == 0 and new[0] == 1
        falling = old[0] == 1 and new[0] == 0
        if falling and self.phase == "wait_low":
            self.low_observed()
        elif rising and self.phase == "stop_wait_high":
            self.phase = "stop_high"
            self.bus.later(self.bus.tick + PHASE_TICKS, self.finish_stop)
        elif rising and self.phase in ("wait_high", "high"):
            ordinary_rise = self.phase == "wait_high"
            self.count += 1
            if self.count <= 8:
                self.sampled = (self.sampled << 1) | new[1]
                self.log("data_rise", bit_index=self.count, sda=new[1],
                         generated_high=ordinary_rise)
            elif self.count == 9:
                ack = {"tick": self.bus.tick, "byte_index": self.byte_index,
                       "ack": new[1] == 0, "sampled_word": self.sampled}
                self.acks.append(ack)
                self.log("ack_rise", sda=new[1], generated_high=ordinary_rise)
            if ordinary_rise:
                self.phase = "high"
                self.bus.later(self.bus.tick + PHASE_TICKS, self.pull_clock_low)


class _Target:
    def __init__(self, bus):
        self.bus = bus
        self.phase = "idle"
        self.kind = "address"
        self.bits = 0
        self.value = 0
        self.selected = False
        self.events = []
        self.received = []
        self.starts = 0
        self.stops = 0
        self.ack_assertions = 0
        self.ack_releases = 0

    def log(self, event, **values):
        self.events.append(dict(tick=self.bus.tick, event=event, **values))

    def observe(self, old, new):
        # A transition of both pins is not classified as START/STOP here.
        if old[0] == new[0] == 1 and old[1] != new[1]:
            if new[1] == 0:
                self.starts += 1
                self.phase = "receive"
                self.kind = "address"
                self.bits = self.value = 0
                self.selected = False
                self.bus.drive("target", sda=False, reason="START resets receiver")
                self.log("start")
            else:
                self.stops += 1
                self.phase = "idle"
                self.bits = self.value = 0
                self.bus.drive("target", sda=False, reason="STOP resets receiver")
                self.log("stop")
            return
        rising = old[0] == 0 and new[0] == 1
        falling = old[0] == 1 and new[0] == 0
        if rising and self.phase == "receive":
            self.value = (self.value << 1) | new[1]
            self.bits += 1
            self.log("data_rise", kind=self.kind, bit_index=self.bits, sda=new[1])
            if self.bits == 8:
                self.received.append({"tick": self.bus.tick, "kind": self.kind,
                                      "value": self.value})
                if self.kind == "address":
                    self.selected = self.value == (ADDRESS << 1)
                self.phase = "ack_pending" if self.selected else "ignore"
                self.log("byte", kind=self.kind, value=self.value)
        elif falling and self.phase == "ack_pending":
            self.bus.drive("target", sda=True, reason="ACK after eighth falling edge")
            self.ack_assertions += 1
            self.phase = "ack_low"
            self.log("ack_asserted", kind=self.kind)
        elif rising and self.phase == "ack_low":
            self.phase = "ack_high"
            self.log("ack_ninth_rise", kind=self.kind)
        elif falling and self.phase == "ack_high":
            self.bus.drive("target", sda=False, reason="ACK release on ninth falling edge")
            self.ack_releases += 1
            self.log("ack_released", kind=self.kind)
            self.phase = "receive"
            self.kind = "data"
            self.bits = self.value = 0


def simulate(glitch_width=None, controller_threshold=5, target_threshold=7):
    """Return a JSON-serializable full START/address/data/STOP-attempt fixture.

    ``None`` disables injection; positive widths up to 50 ticks fit comfortably
    within the selected ordinary high phase. Thresholds are integers 1..30 so
    ordinary 100-tick phases exceed all filter thresholds in this fixture.
    """
    for name, value in (("controller_threshold", controller_threshold),
                        ("target_threshold", target_threshold)):
        if type(value) is not int or not 1 <= value <= 30:
            raise ValueError(name + " must be an integer in 1..30")
    if glitch_width is not None and (
            type(glitch_width) is not int or not 1 <= glitch_width <= 50):
        raise ValueError("glitch_width must be None or an integer in 1..50")
    bus = _Bus(glitch_width)
    controller, target = _Controller(bus), _Target(bus)
    endpoints = [(controller, _Filter(controller_threshold)),
                 (target, _Filter(target_threshold))]
    filtered_changes = {"controller": [[0, [1, 1]]], "target": [[0, [1, 1]]]}
    elapsed = 0
    for tick in range(MAX_TICKS + 1):
        bus.tick = tick
        # Mature all endpoint filters before resolving any newly changed intent.
        updates = [(endpoint, filt.expire(tick)) for endpoint, filt in endpoints]
        for name, (endpoint, (old, new)) in zip(filtered_changes, updates):
            if old != new:
                filtered_changes[name].append([tick, list(new)])
                endpoint.observe(old, new)
        # The external fixture triggers from logged controller progress. Neither
        # endpoint reads injection settings or changes behavior because of them.
        if controller.events:
            event = controller.events[-1]
            if (event["tick"] == tick and event["event"] == "data_rise" and
                    event["byte_index"] == 1 and event["bit_index"] == 4 and
                    event["generated_high"]):
                bus.arm_glitch(tick)
        # Expiry precedes scheduled raw transitions at the same integer tick.
        while bus.queue and bus.queue[0][0] == tick:
            _, _, callback = heapq.heappop(bus.queue)
            callback()
        if bus.resolve():
            for _, filt in endpoints:
                filt.observe_raw(tick, bus.raw)
        elapsed = tick
        if (controller.done_tick is not None and not bus.queue and
                tick >= controller.done_tick + SETTLE_TICKS):
            break
    else:
        raise RuntimeError("fixture failed to reach controller STOP attempt")

    released = not any(bus.drives["controller"])
    held = bool(bus.drives["target"][1])
    return {
        "model": "causal-two-endpoint-stable-level-v1",
        "raw_changes": bus.changes,
        "filtered_changes": filtered_changes,
        "elapsed_ticks": elapsed,
        "tick_ns_assumption": 10,
        "phase_ticks": PHASE_TICKS,
        "controller_threshold": controller_threshold,
        "target_threshold": target_threshold,
        "injection": bus.injection,
        "driver_intents": bus.intents,
        "final_drives": {name: {"scl_pull_low": drive[0], "sda_pull_low": drive[1]}
                         for name, drive in bus.drives.items()},
        "final_bus": list(bus.raw),
        "controller": {
            "phase": controller.phase, "observed_clock_count": controller.count,
            "intended_address": ADDRESS, "intended_data": DATA,
            "acks": controller.acks, "events": controller.events,
        },
        "target": {
            "phase": target.phase, "kind": target.kind,
            "bits": target.bits, "partial_value": target.value,
            "received": target.received, "starts": target.starts,
            "stops": target.stops, "ack_assertions": target.ack_assertions,
            "ack_releases": target.ack_releases, "events": target.events,
        },
        "assertions": {
            "controller_released": released,
            "injector_released": not any(bus.drives["injector"]),
            "target_holds_sda": held,
            "bus_released": bus.raw == (1, 1),
            "sda_held_after_controller_release": released and held and bus.raw == (1, 0),
            "target_observed_stop": target.stops > 0,
        },
        "assumptions": [
            "Ideal wired-AND open-drain bus with instantaneous pull-up on release.",
            "Each endpoint causally observes its own equal-per-pin stable-level filters.",
            "A dwell equal to threshold is accepted; filter expiry precedes raw changes.",
            "Controller byte count follows observed SCL rises; SDA changes only in generated low phases.",
            "Controller attempts STOP after one data byte even if it observed NACK.",
            "Target ACK persists from its eighth falling edge until its ninth falling edge.",
            "No clock stretching, arbitration, recovery clocks, target reset timeout, or analogue effects.",
            "10 ns per tick is a chosen simulation scale, not measured hardware timing.",
            "The final held observation is finite; no future action is scheduled in this model.",
        ],
        "source": "https://www.ti.com/lit/pdf/scpa069",
    }


def _directed_checks():
    clean = simulate()
    fault = simulate(6)
    assert [item["value"] for item in clean["target"]["received"]] == [0xA0, 0x0A]
    assert clean["assertions"]["bus_released"]
    assert clean["target"]["ack_assertions"] == clean["target"]["ack_releases"] == 2
    assert [item["value"] for item in fault["target"]["received"]] == [0xA0, 0x05]
    assert fault["target"]["phase"] == "ack_high"
    assert fault["assertions"]["sda_held_after_controller_release"]
    assert fault["target"]["ack_assertions"] == 2
    assert fault["target"]["ack_releases"] == 1
    for threshold in (5, 7):
        same = simulate(6, threshold, threshold)
        assert same["assertions"]["bus_released"]
    for width in range(1, 5):
        rejected = simulate(width)
        assert [item["value"] for item in rejected["target"]["received"]] == [0xA0, DATA]
        assert rejected["assertions"]["bus_released"]
    return {"clean": {"target_bytes": [i["value"] for i in clean["target"]["received"]],
                      "final_bus": clean["final_bus"]},
            "fault": {"target_bytes": [i["value"] for i in fault["target"]["received"]],
                      "final_bus": fault["final_bus"], "phase": fault["target"]["phase"]}}


if __name__ == "__main__":
    print(json.dumps(_directed_checks(), indent=2))
