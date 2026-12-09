"""Restricted TMP117 comparator using registers and an independent countdown.

This is a transaction-level conventional implementation, not a pin-level I2C
target or a complete TMP117 model. A process() read is an atomic register
snapshot followed by read-clear. The two supported policies specify the order
of that event against a coincident conversion completion; neither claims the
datasheet fixes the exact internal sampling edge of a physical I2C read.

TI TMP117 Rev. D sections 7.4.2, 7.4.3 and 7.6.2--7.6.3 establish the selected
shutdown, one-shot, temperature, ready, read-clear and ALERT behavior:
https://www.ti.com/lit/ds/symlink/tmp117.pdf

Initial state is a configured test fixture, not the chip's power-on state.
Temperature words are injected digital results. EEPROM, continuous mode,
averaging, thermal-limit flags, analog conversion and I2C timeout are excluded.
Only MOD[11:10], POL[3] and DR[2] may be written. With DR=0 the unimplemented
thermal-alert flags are held inactive, so scored data-ready cases use DR=1.

The implementation stores a remaining-cycle counter, not a completion-event
queue or absolute deadline. Bus state does not enter the countdown logic.
Elapsed idle cycles are arithmetically equivalent to repeated counter clocks.
"""


READY = 1 << 13
MODE_MASK = 3 << 10
SHUTDOWN = 1 << 10
ONE_SHOT = 3 << 10
POLARITY = 1 << 3
DATA_READY_SELECT = 1 << 2
WRITABLE_MASK = MODE_MASK | POLARITY | DATA_READY_SELECT


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer in [{low}, {high}]")


class Sensor:
    """Independent register/timer implementation of the declared subset.

    ``process(tick, operation)`` accepts nondecreasing integer clock ticks and
    one of None, ('read', register), ('write_config', word, next_temperature),
    or ('bus', scl). Register 0 is temperature and register 1 configuration.
    A read returns a 16-bit word; other operations return None. Multiple calls
    at one tick are ordered calls: an already processed completion cannot be
    moved after a later call by selecting read_first.

    Configuration writes always follow any completion at the same tick. A
    one-shot write while a conversion remains active is outside this subset
    and raises ValueError. A shutdown write aborts an unfinished conversion.
    Writes preserve ready, including rearming after an unread completion.
    Invalid calls are validated before any time or state advances.
    Reads and configuration writes are rejected while the modeled SCL level
    is low: they represent a completed word, which a stalled bus cannot supply.
    """

    def __init__(self, initial_temperature=0x0C80, conversion_ticks=310000,
                 tie_policy="completion_first"):
        _integer(initial_temperature, 0, 0xFFFF, "initial_temperature")
        _integer(conversion_ticks, 1, (1 << 63) - 1, "conversion_ticks")
        if tie_policy not in ("completion_first", "read_first"):
            raise ValueError("tie_policy must be completion_first or read_first")
        self.conversion_ticks = conversion_ticks
        self.tie_policy = tie_policy
        self.tick = 0
        self.temperature = initial_temperature
        self.pending_temperature = initial_temperature
        self.remaining = 0
        self.busy = False
        self.ready = False
        self.dr = True
        self.polarity = False
        self.scl = 1
        self.events = []

    @property
    def config(self):
        return ((ONE_SHOT if self.busy else SHUTDOWN)
                | (POLARITY if self.polarity else 0)
                | (DATA_READY_SELECT if self.dr else 0)
                | (READY if self.ready else 0))

    @property
    def alert_level(self):
        asserted = self.dr and self.ready
        return int(asserted if self.polarity else not asserted)

    def snapshot(self):
        """JSON-compatible externally inspectable state after a process call."""
        return {
            "tick": self.tick,
            "temperature": self.temperature,
            "config": self.config,
            "ready": self.ready,
            "busy": self.busy,
            "remaining": self.remaining,
            "scl": self.scl,
            "alert_level": self.alert_level,
        }

    def state_bits(self):
        """Analytical payload inventory; neither synthesis nor total area.

        Includes a separate active flag even though an RTL implementation may
        derive it from the countdown. The preloaded pending result is charged
        here as model data. The constant timer reload and selected tie policy
        are fixed at construction; a runtime-programmable reload costs extra.
        I2C frontend, harness clock/SCL bookkeeping and event history excluded.
        """
        fields = {
            "temperature": 16,
            "pending_temperature": 16,
            "remaining": self.conversion_ticks.bit_length(),
            "active": 1,
            "ready": 1,
            "dr_select": 1,
            "polarity": 1,
        }
        return {"fields": fields, "total": sum(fields.values())}

    def _set_ready(self, ready, tick, reason):
        if self.ready != ready:
            self.ready = ready
            self.events.append({
                "tick": tick, "event": "ready", "ready": ready,
                "alert_level": self.alert_level, "reason": reason,
            })

    def _complete(self, tick):
        self.temperature = self.pending_temperature
        self.remaining = 0
        self.busy = False
        self.events.append({
            "tick": tick, "event": "complete",
            "temperature": self.temperature,
        })
        self._set_ready(True, tick, "completion")

    def _validate(self, tick, operation):
        _integer(tick, self.tick, (1 << 63) - 1, "tick")
        if operation is None:
            return
        if not isinstance(operation, tuple) or not operation:
            raise ValueError("operation must be a nonempty tuple or None")
        name = operation[0]
        if name in ("read", "write_config") and self.scl == 0:
            raise ValueError("a transaction cannot complete while SCL is held low")
        if name == "read" and len(operation) == 2:
            _integer(operation[1], 0, 1, "register")
        elif name == "bus" and len(operation) == 2:
            _integer(operation[1], 0, 1, "scl")
        elif name == "write_config" and len(operation) == 3:
            _, config, next_temperature = operation
            _integer(config, 0, 0xFFFF, "config")
            _integer(next_temperature, 0, 0xFFFF, "next_temperature")
            if config & ~WRITABLE_MASK:
                raise ValueError("configuration bits outside MOD, POL and DR are unsupported")
            if config & MODE_MASK not in (SHUTDOWN, ONE_SHOT):
                raise ValueError("only shutdown and one-shot modes are supported")
            if (config & MODE_MASK == ONE_SHOT and self.busy
                    and tick - self.tick < self.remaining):
                raise ValueError("one-shot retrigger before completion is outside this subset")
        else:
            raise ValueError("unknown operation or wrong tuple length")

    def process(self, tick, operation=None):
        self._validate(tick, operation)
        elapsed = tick - self.tick
        deferred_completion = False
        if self.busy:
            if elapsed < self.remaining:
                self.remaining -= elapsed
            elif (elapsed == self.remaining and operation is not None
                  and operation[0] == "read" and self.tie_policy == "read_first"):
                # A zero counter with active=True exists only inside this call.
                self.remaining = 0
                deferred_completion = True
            else:
                self._complete(self.tick + self.remaining)
        self.tick = tick

        result = None
        if operation is not None:
            name = operation[0]
            if name == "read":
                register = operation[1]
                result = self.temperature if register == 0 else self.config
                self.events.append({
                    "tick": tick, "event": "read", "register": register,
                    "value": result,
                })
                self._set_ready(False, tick, "read")
            elif name == "bus":
                self.scl = operation[1]
                self.events.append({"tick": tick, "event": "bus", "scl": self.scl})
            elif name == "write_config":
                _, config, next_temperature = operation
                old_alert = self.alert_level
                self.dr = bool(config & DATA_READY_SELECT)
                self.polarity = bool(config & POLARITY)
                if config & MODE_MASK == ONE_SHOT:
                    self.pending_temperature = next_temperature
                    self.remaining = self.conversion_ticks
                    self.busy = True
                else:
                    if self.busy:
                        self.events.append({"tick": tick, "event": "abort"})
                    self.remaining = 0
                    self.busy = False
                self.events.append({
                    "tick": tick, "event": "write_config", "config": config,
                    "next_temperature": next_temperature,
                })
                if self.alert_level != old_alert:
                    self.events.append({
                        "tick": tick, "event": "alert",
                        "alert_level": self.alert_level, "reason": "config",
                    })
        if deferred_completion:
            self._complete(tick)
        return result
