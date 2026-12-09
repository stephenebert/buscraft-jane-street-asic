# SPDX-License-Identifier: Apache-2.0
"""Explicit-call continuous-clock controller for the bounded MCP trigger trial.

This is board-side MicroPython code. Import performs no I/O. The default
20 MHz / 50 ms window is unchanged. An explicit experimental 40 MHz profile
uses 24 ms, below its 26.208 ms MCP-program watchdog. A valid
receipt records a sampled P2 rise before that deadline; it does not establish
that a physical MCP or Linux host received it.
"""
from loader import Loader, LoaderError, SDK_REVISION, ROUTED_PROFILES, valid_engine
from clock_profiles import DEFAULT, EXPERIMENTAL, SIMULATION, profile, identity, validate_identity

FREQUENCY_HZ = 20_000_000
ACTIVE_LIMIT_US = 50_000


class ContinuousClockLoader(Loader):
    """Shared PWM transport; no P2 event or bounded-trial policy."""
    clock_profile = DEFAULT
    frequency_hz = FREQUENCY_HZ
    active_limit_us = ACTIVE_LIMIT_US
    clocks_per_us = 20

    def __init__(self, tt, design, sleep_ms, sleep_us, ticks_us, ticks_diff,
                 *, clock_profile=DEFAULT, **kwargs):
        try:
            selected = profile(clock_profile)
            if clock_profile == SIMULATION and kwargs.get("hardware_profile") != "flex-quad-wide-v1":
                raise ValueError("50 MHz test requires the Build 7 simulation profile")
            if kwargs.get("hardware_profile") == "flex-quad-wide-v1" and clock_profile != SIMULATION:
                raise ValueError("Build 7 requires the simulated 50 MHz clock profile")
            if clock_profile == EXPERIMENTAL and kwargs.get("hardware_profile") not in ROUTED_PROFILES:
                raise ValueError("experimental 40 MHz requires flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        except ValueError as error:
            raise LoaderError(str(error))
        self.clock_profile = clock_profile
        self.frequency_hz = selected["frequency_hz"]
        self.active_limit_us = selected["active_limit_us"]
        self.clocks_per_us = selected["clocks_per_us"]
        self.phase = "manual"
        self.sleep_us, self.ticks_us, self.ticks_diff = sleep_us, ticks_us, ticks_diff
        self.armed_at = self.event = self.monitor_error = None
        self.image = None
        self.finished = False
        super().__init__(tt, design, sleep_ms, **kwargs)
        try:
            # Switching clock sources under asserted reset avoids executing a
            # possible partial first PWM pulse. This also invalidates RAM: load
            # the program AFTER this handover, with the clock already running.
            tt.reset_project(True)
            tt.ui_in.value = 0
            tt.uio_in.value = 0
            self.request = 0
            tt.clock_project_PWM(selected["frequency_hz"], duty_u16=32768,
                                 max_rp2040_freq=133_000_000)
            self.sleep_us(10)
            if not tt.is_auto_clocking or tt.auto_clocking_freq != self.frequency_hz:
                raise LoaderError("clock profile PWM frequency readback mismatch")
            tt.reset_project(False)
            self.sleep_us(10)
            self.phase = "continuous"
            self._new_link()  # PWM handover reset invalidates the manual link
            self._ownership()
            if int(tt.uo_out.value) != 0 or (self.hardware_profile == "legacy-v1" and int(tt.uio_out.value) & 8):
                raise LoaderError("reset release did not leave zero status and ACK")
        except BaseException as error:
            self._recover(error)

    def _ownership(self):
        if self.phase == "manual":
            return super()._ownership()
        tt = self.tt
        if not self.prepared:
            raise LoaderError("new startup is required after a controller failure")
        if tt.shuttle.enabled is not self.design:
            raise LoaderError("selected project changed")
        # Never call tt.clk() under PWM: the actual SDK returns a PWM object.
        if tt.mode != 1 or not tt.is_auto_clocking or tt.auto_clocking_freq != self.frequency_hz or tt.rst_n() != 1:
            raise LoaderError("continuous clock/reset ownership changed")
        if tt.apply_configs or (tt.manual_project_clock is not None and tt.manual_project_clock.monitoring):
            raise LoaderError("automatic configuration/manual clock monitor enabled")
        if int(tt.uio_oe_pico.value) != self.pico_mask:
            raise LoaderError("Pico drive mask does not match hardware profile")
        if not all(getattr(tt.pins, "uio%d" % i).mode == tt.pins.IN and getattr(tt.pins, "uio%d" % i).pull is None for i in range(0 if self.hardware_profile != "legacy-v1" else 3, 8)):
            raise LoaderError("ACK/protocol input direction or pull changed")
        if not all(getattr(tt.pins, "ui_in%d" % i).mode == tt.pins.OUT for i in range(8)):
            raise LoaderError("loader data ownership changed")

    def _advance(self, clocks):
        if self.phase == "manual":
            return super()._advance(clocks)
        self._ownership()
        self.sleep_us(max(2, (clocks + self.clocks_per_us - 1) // self.clocks_per_us))

    def _clock_identity(self):
        selected = profile(self.clock_profile)
        for key in ("frequency_hz", "active_limit_us", "clocks_per_us"):
            if type(getattr(self, key)) is not int or getattr(self, key) != selected[key]:
                raise LoaderError("controller timing configuration changed: " + key)
        return identity(self.clock_profile)

    def step(self, clocks):
        """PWM owns the clock; manual GPIO edges would corrupt that waveform."""
        raise LoaderError("manual stepping is unavailable with the continuous PWM clock")

    def _command(self, command, value):
        if self.hardware_profile != "legacy-v1":
            return super()._command(command, value)
        try:
            self._ownership()
            if (int(self.tt.uio_out.value) >> 3 & 1) != self.request:
                raise LoaderError("ACK does not match previous request")
            self.tt.ui_in.value = value
            self.tt.uio_in.value = command << 1 | self.request
            self.sleep_us(2)  # at least forty complete project-clock periods
            self.request ^= 1
            self.tt.uio_in.value = command << 1 | self.request
            began = self.ticks_us()
            while self.ticks_diff(self.ticks_us(), began) < 1000:
                self.sleep_us(2)
                if (int(self.tt.uio_out.value) >> 3 & 1) == self.request:
                    if int(self.tt.uo_out.value) & 0xC0:
                        raise LoaderError("ASIC rejected command or program faulted")
                    self.commands += 1
                    return
            raise LoaderError("ACK timeout with continuous clock")
        except BaseException as error:
            self._recover(error)

    def _is_peer(self, engine):
        return valid_engine(self.hardware_profile, engine) and engine != self.engine_index

    def start_peer(self, engine, words, *, pin_mapping=None, writable_mask=None):
        """Load/start a different engine before ARM, using this shared link.

        The peer runs under the same uninterrupted PWM. FINISH/close remain
        global shutdown operations, so use this bounded trial exclusively.
        """
        if not self._is_peer(engine):
            raise LoaderError("start_peer requires another engine on this profile")
        if self.armed_at is not None or self.finished:
            raise LoaderError("configure the peer before arming this trial")
        if self.hardware_profile in ROUTED_PROFILES:
            from routing_host import validate_routes
            try:
                pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
            except ValueError as error:
                raise LoaderError(str(error))
        elif pin_mapping is not None or writable_mask is not None:
            raise LoaderError("pin declarations require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        from flex_host import CommandRejected
        # Engine.replace prevalidates the full image before any I/O.
        try:
            peer = self._link.engine(engine)
            receipt = (peer.replace_verified(words) if self._diagnostic_mode()
                       else peer.replace(words))
            if self.hardware_profile in ROUTED_PROFILES:
                receipt.update(peer.configure_pins(pin_mapping, writable_mask))
            peer.start()
            self._link.engine(self.engine_index).status()
            receipt["hardware_profile"] = self.hardware_profile
            receipt["program_verification"] = getattr(self, "program_verification", "ack-only")
            if self._diagnostic_mode():
                receipt["hardware_identity"] = dict(receipt["identity"])
            return receipt
        except (ValueError, CommandRejected) as error:
            raise LoaderError(str(error))
        except BaseException as error:
            self._recover(error)


class ContinuousLoader(ContinuousClockLoader):
    """Bounded MCP/P2 trial, separate from the generic service controller."""

    def replace(self, words):
        if self.armed_at is not None:
            raise LoaderError("one arm per controller instance; restart for a new trial")
        self.image = None
        words = self._program_words(words)
        result = super().replace(words)
        try:
            import uhashlib as hashlib
            import ubinascii as binascii
        except ImportError:
            import hashlib, binascii
        image = bytearray()
        for word in words:
            image.extend((word >> 8, word & 255))
        # Retain the historical receipt hash for compatibility and label its
        # encoding. New tooling compares the canonical little-endian digest.
        self.image = dict(program_word_count=len(words), program_encoding="uint16-big-endian",
                          program_sha256=binascii.hexlify(hashlib.sha256(image).digest()).decode())
        image = bytearray()
        for word in words:
            image.extend((word & 255, word >> 8))
        self.image.update(image_encoding="uint16-little-endian",
                          image_sha256=binascii.hexlify(hashlib.sha256(image).digest()).decode())
        result["clock"] = "continuous_pwm"
        result.update(self._clock_identity())
        result.update(self.image)
        return result

    def select_engine(self, engine, **kwargs):
        if self.armed_at is not None:
            raise LoaderError("engine selection is fixed during an armed trial")
        result = super().select_engine(engine, **kwargs)
        self.image = None  # image receipt belongs to the selected engine
        return result

    def describe(self):
        """Configuration only: host validates identity before it asks for ARM."""
        if self.image is None:
            raise LoaderError("a successfully loaded program image is required")
        return dict(state="loaded", hardware_profile=self.hardware_profile,
                    engine=self.engine_index, board_identity=self.board_identity,
                    sdk_revision=SDK_REVISION, **dict(self._clock_identity(), **dict(self.image, **dict(self._routing_receipt(), **self._verification_receipt()))))

    def arm(self, *, clock_profile=None, frequency_hz=None, active_limit_us=None):
        # Experimental ARM must acknowledge the timing contract before START.
        # The original no-argument 20 MHz request remains valid.
        self._clock_identity()
        requested = {"clock_profile": clock_profile, "frequency_hz": frequency_hz,
                     "active_limit_us": active_limit_us}
        if self.clock_profile != DEFAULT or any(value is not None for value in requested.values()):
            try:
                validate_identity(requested, self.clock_profile)
            except ValueError as error:
                raise LoaderError(str(error))
        if self.armed_at is not None or self.finished:
            raise LoaderError("one arm per controller instance")
        if self.image is None:
            raise LoaderError("a successfully loaded program image is required")
        verification = self._verification_receipt()
        if self.hardware_profile in ROUTED_PROFILES and not self.writable_mask & 4:
            raise LoaderError("arm requires logical P2 write permission")
        routes = self._routing_receipt()
        self._ownership()
        if int(self.tt.uo_out.value) & self.status_mask or int(self.tt.uio_out.value) & self._event_mask():
            raise LoaderError("arm requires stopped, clean core and initial P2 LOW")
        began = self.ticks_us()  # conservative: before START crosses CDC
        self._command(3, 1)
        self.armed_at = began  # only a completed, accepted START consumes ARM
        try:
            status = int(self.tt.uo_out.value)
            if status & self.status_mask != self.running_mask or int(self.tt.uio_out.value) & self._event_mask():
                raise LoaderError("START did not establish clean running P2 LOW")
            return dict(state="armed", status=status,
                        **self._clock_identity(),
                        event_seen=False, board_identity=self.board_identity,
                        sdk_revision=SDK_REVISION, hardware_profile=self.hardware_profile,
                        engine=self.engine_index, **dict(self.image, **dict(routes, **verification)))
        except BaseException as error:
            # START already succeeded. A failed read or receipt must invalidate
            # this trial without resetting the peer or stopping its clock.
            self._recover(error)

    def start(self):
        return self.arm()

    def poll(self):
        if self.armed_at is None or self.finished:
            raise LoaderError("no active trial")
        if self.monitor_error is not None:
            raise LoaderError(self.monitor_error)
        self._ownership()
        status = int(self.tt.uo_out.value)
        p2 = bool(int(self.tt.uio_out.value) & self._event_mask())
        elapsed = self.ticks_diff(self.ticks_us(), self.armed_at)
        if self.event is None:
            if elapsed >= self.active_limit_us:
                raise LoaderError("no timely P2 observation before %d ms deadline" % (self.active_limit_us // 1000))
            if status & self.status_mask != self.running_mask:
                raise LoaderError("ASIC stopped, paused or faulted before P2 observation")
            if p2:
                self.event = dict(event_elapsed_us=elapsed, event_status=status,
                                  p2_high_observed=True)
        result = dict(state="armed", elapsed_us=elapsed, event_seen=self.event is not None,
                      p2_high=p2, status=status, **self._clock_identity())
        if self.event is not None:
            result.update(self.event)
        return result

    def monitor(self):
        """Latch P2 locally; do not wait for a host USB POLL to observe it."""
        try:
            while True:
                result = self.poll()
                if result["event_seen"]:
                    return result
                self.sleep_us(10)
        except BaseException as error:
            self.monitor_error = str(error)
            try:
                self._recover(error)
            except LoaderError:
                pass
            return dict(state="invalid", event_seen=False, error=self.monitor_error)

    def finish(self, require_event=True):
        if require_event is not True:
            raise LoaderError("this bounded physical profile requires a P2 event")
        if self.monitor_error is not None:
            raise LoaderError(self.monitor_error)
        if self.armed_at is None or self.finished or self.event is None:
            raise LoaderError("a locally observed timely P2 event is required")
        self._ownership()
        result = dict(state="complete", event_seen=True, stimulus_valid=True,
                      **self._clock_identity(),
                      elapsed_us=self.ticks_diff(self.ticks_us(), self.armed_at),
                      post_event_status=int(self.tt.uo_out.value),
                      board_identity=self.board_identity, sdk_revision=SDK_REVISION,
                      hardware_profile=self.hardware_profile, engine=self.engine_index,
                      **dict(self.event, **dict(self.image, **dict(self._routing_receipt(), **self._verification_receipt()))))
        # A later fault is reported, not assigned a cause. In particular a
        # blocking-driver test may outlive the watchdog after the valid edge.
        self.close()
        return result

    def close(self):
        self.finished = True
        self.image = self.event = self.armed_at = None
        return super().close()


def _transport_failed(loader, error, direction):
    """Transport termination owns global close; preserve operator interrupts."""
    try:
        loader.close()
    except BaseException as cleanup_error:
        if not isinstance(error, Exception):
            raise error
        if not isinstance(cleanup_error, Exception):
            raise
        raise LoaderError('%s failed: %s; shutdown failed: %s' %
                          (direction, error, cleanup_error)) from error
    raise error


def _ascii_json(text):
    """Escape Unicode so character counts and UTF-8 byte counts agree.

    MicroPython JSON may emit raw Unicode and stdout.write counts UTF-8 bytes.
    Keep the usual ASCII response unchanged without allocating another string.
    """
    parts = None
    start = 0
    for index, char in enumerate(text):
        value = ord(char)
        if value < 128:
            continue
        if parts is None:
            parts = []
        parts.append(text[start:index])
        if value <= 0xffff:
            parts.append("\\u%04x" % value)
        else:
            value -= 0x10000
            parts.append("\\u%04x\\u%04x" %
                         (0xd800 + (value >> 10), 0xdc00 + (value & 0x3ff)))
        start = index + 1
    if parts is None:
        return text
    parts.append(text[start:])
    return "".join(parts)


def _write_all(stream, text):
    """Accept a complete text reply before monitoring; no delivery guarantee.

    A None return is supported only for adapters whose write accepts all text.
    Counted writers must make progress; an invalid count terminates transport.
    """
    while text:
        written = stream.write(text)
        if written is None:
            return
        if type(written) is not int or not 0 < written <= len(text):
            raise LoaderError("output write returned an invalid character count")
        if written == len(text):
            return
        text = text[written:]


def _raw_channel_begin(input_stream, restore_interrupt_char):
    """Disable Ctrl-C only on MicroPython's real stdin, not arbitrary streams.

    MicroPython has no getter for the previous interrupt character. The caller
    declares what to restore (3 by default, -1 if interrupts should stay off).
    """
    if type(restore_interrupt_char) is not int or not -1 <= restore_interrupt_char <= 255:
        raise LoaderError("restore_interrupt_char must be -1 through 255")
    import sys
    if input_stream is sys.stdin and getattr(sys.implementation, 'name', None) == 'micropython':
        import micropython
        micropython.kbd_intr(-1)
        return micropython
    return None


def run_server(loader, input_stream, output_stream, *, restore_interrupt_char=3):
    """Run the raw channel with MicroPython stdin Ctrl-C disabled."""
    runtime = _raw_channel_begin(input_stream, restore_interrupt_char)
    try:
        return _run_server(loader, input_stream, output_stream)
    finally:
        if runtime is not None:
            runtime.kbd_intr(restore_interrupt_char)


def _run_server(loader, input_stream, output_stream):
    """Line-delimited JSON on a raw USB serial channel, with matching IDs.

    ARM acknowledgement is flushed before local monitoring. A queued FINISH
    is read only after monitoring has latched an event or rejected the trial.
    Configure raw/echo-free serial externally; do not multiplex a REPL here.
    """
    try:
        import ujson as json
    except ImportError:
        import json
    previous_id = -1
    while True:
        try:
            line = input_stream.readline()
        except BaseException as error:
            _transport_failed(loader, error, 'input')
        if not line:
            loader.close()
            return
        request_id, monitor = None, False
        try:
            request = json.loads(line)
            request_id = request.get("id")
            if type(request_id) is not int or request_id <= previous_id:
                raise LoaderError("request ID must be a strictly increasing integer")
            previous_id = request_id
            op = request.get("op")
            if op == "describe":
                result = loader.describe()
            elif op == "arm":
                if any(key in request for key in ("clock_profile", "frequency_hz", "active_limit_us")):
                    result = loader.arm(clock_profile=request.get("clock_profile"),
                        frequency_hz=request.get("frequency_hz"), active_limit_us=request.get("active_limit_us"))
                else:
                    result = loader.arm()
                monitor = True
            elif op == "poll":
                result = loader.poll()
            elif op == "finish":
                result = loader.finish(request.get("require_event", True))
            elif op == "close":
                result = loader.close()
            else:
                raise LoaderError("unsupported operation")
            response = dict(id=request_id, ok=True, result=result)
        except Exception as error:
            if monitor:
                # ARM returned, but its response envelope could not be built.
                # Report an invalid trial; do not monitor it as an accepted ARM.
                monitor = False
                if loader.prepared:
                    try:
                        loader._recover(error)
                    except Exception as recovery_error:
                        error = recovery_error
            response = dict(id=request_id, ok=False, error=str(error))
            if loader.hardware_profile == "legacy-v1":
                try:
                    loader.close()
                except Exception as cleanup_error:
                    response["cleanup_error"] = str(cleanup_error)
            else:
                if loader.finished:
                    # CLOSE/FINISH may have reset the chip before a later
                    # shutdown step failed. Do not certify that no reset ran.
                    response["global_shutdown_attempted"] = True
                    response["global_reset_issued"] = None
                else:
                    response["global_reset_issued"] = False
        except BaseException as error:
            # Aborting a command must not reset a peer on the shared clock.
            # Recovery invalidates the session and releases Pico GPIOs, then
            # propagates the interruption instead of sending a JSON reply.
            if loader.prepared:
                loader._recover(error)
            raise
        try:
            _write_all(output_stream, _ascii_json(json.dumps(response)) + "\n")
            # MicroPython's unbuffered sys.stdout has no flush method.
            # Buffered CPython/other stream adapters must flush if available.
            flush = getattr(output_stream, "flush", None)
            if flush is not None:
                flush()
        except BaseException as error:
            _transport_failed(loader, error, 'output')
        if monitor:
            try:
                loader.monitor()
            except BaseException as error:
                if loader.prepared:
                    loader._recover(error)
                raise
        if loader.finished:
            return
