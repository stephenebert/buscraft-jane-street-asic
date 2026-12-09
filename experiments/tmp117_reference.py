"""Absolute-deadline specification for the restricted TMP117 experiment.

Policy is in docs/tmp117-experiment-contract.md. This is a transaction model,
not I2C framing or a complete sensor. The conventional model is independent.
"""


class Sensor:
    def __init__(self, initial_temperature=0x0C80, conversion_ticks=310000,
                 tie_policy="completion_first"):
        if type(initial_temperature) is not int or not 0 <= initial_temperature <= 65535:
            raise ValueError("temperature must be a 16-bit word")
        if type(conversion_ticks) is not int or not 1 <= conversion_ticks <= 2**63 - 1:
            raise ValueError("conversion ticks must be positive and bounded")
        if tie_policy not in ("completion_first", "read_first"):
            raise ValueError("unsupported tie policy")
        self.tick = 0
        self.temperature = initial_temperature
        self.conversion_ticks = conversion_ticks
        self.tie_policy = tie_policy
        self.control = 0x0404
        self.ready = False
        self.deadline = None
        self.pending = None
        self.scl = 1
        self.events = []

    @property
    def alert_level(self):
        active = self.ready and bool(self.control & 4)
        return int(active) if self.control & 8 else int(not active)

    def snapshot(self):
        return dict(tick=self.tick, temperature=self.temperature,
                    config=self.control | (int(self.ready) << 13), ready=self.ready,
                    busy=self.deadline is not None,
                    remaining=0 if self.deadline is None else self.deadline - self.tick,
                    scl=self.scl, alert_level=self.alert_level)

    def _set_ready(self, ready, reason):
        if ready != self.ready:
            self.ready = ready
            self.events.append(dict(tick=self.tick, event="ready", ready=ready,
                                    alert_level=self.alert_level, reason=reason))

    def _complete(self):
        self.tick = self.deadline
        self.deadline = None
        self.temperature = self.pending
        self.pending = None
        self.control = (self.control & ~0x0C00) | 0x0400
        self.events.append(dict(tick=self.tick, event="complete", temperature=self.temperature))
        self._set_ready(True, "completion")

    def _validate(self, tick, operation):
        if type(tick) is not int or not self.tick <= tick <= 2**63 - 1:
            raise ValueError("time must be nondecreasing integer clocks")
        if operation is None:
            return
        if not isinstance(operation, tuple) or not operation:
            raise ValueError("operation must be a nonempty tuple")
        if operation[0] == "bus" and len(operation) == 2:
            if type(operation[1]) is not int or operation[1] not in (0, 1):
                raise ValueError("SCL marker must be 0 or 1")
        elif operation[0] == "read" and len(operation) == 2:
            if type(operation[1]) is not int or operation[1] not in (0, 1):
                raise ValueError("unsupported register")
            if not self.scl:
                raise ValueError("a transaction cannot complete while bus is stalled")
        elif operation[0] == "write_config" and len(operation) == 3:
            value, pending = operation[1:]
            if type(value) is not int or not 0 <= value <= 65535 or value & ~0x0C0C:
                raise ValueError("unsupported configuration fields")
            if ((value >> 10) & 3) not in (1, 3):
                raise ValueError("only shutdown and one-shot are supported")
            if type(pending) is not int or not 0 <= pending <= 65535:
                raise ValueError("pending temperature must be a 16-bit word")
            if not self.scl:
                raise ValueError("a transaction cannot complete while bus is stalled")
            if value & 0x0C00 == 0x0C00 and self.deadline is not None and tick < self.deadline:
                raise ValueError("retrigger during conversion is outside this experiment")
        else:
            raise ValueError("unsupported operation")

    def process(self, tick, operation=None):
        self._validate(tick, operation)
        is_read = operation is not None and operation[0] == "read"
        deferred = (self.deadline == tick and is_read and self.tie_policy == "read_first")
        if self.deadline is not None and (self.deadline < tick or self.deadline == tick and not deferred):
            self._complete()
        self.tick = tick
        result = None
        if operation is not None:
            kind = operation[0]
            if kind == "bus":
                self.scl = operation[1]
                self.events.append(dict(tick=tick, event="bus", scl=self.scl))
            elif kind == "read":
                result = self.temperature if operation[1] == 0 else self.control | (int(self.ready) << 13)
                self.events.append(dict(tick=tick, event="read", register=operation[1], value=result))
                self._set_ready(False, "read")
            else:
                _, value, pending = operation
                previous_alert = self.alert_level
                if self.deadline is not None:
                    self.events.append(dict(tick=tick, event="abort"))
                self.control = value
                if value & 0x0C00 == 0x0C00:
                    self.deadline = tick + self.conversion_ticks
                    self.pending = pending
                else:
                    self.deadline = self.pending = None
                self.events.append(dict(tick=tick, event="write_config", config=value,
                                        next_temperature=pending))
                if self.alert_level != previous_alert:
                    self.events.append(dict(tick=tick, event="alert", alert_level=self.alert_level,
                                            reason="config"))
        if deferred:
            self._complete()
        return result
