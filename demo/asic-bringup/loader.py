# SPDX-License-Identifier: Apache-2.0
"""Explicit-call MicroPython loader. Importing this module performs no I/O.

Copy startup.py and the selected host modules beside this file on the board.
This deliberately slow manual-clock controller is a bring-up smoke test, not a
20 MHz host implementation. The caller must identify and isolate the board.
"""
from startup import prepare, SDK_REVISION, StartupError, _shutdown


ROUTED_PROFILES = ("flex-v3", "flex-sram-512", "flex-quad-512", "flex-quad-wide-v1")
PROGRAM_WORDS = {"legacy-v1": 64, "flex-v2": 128, "flex-v3": 128,
                 "flex-sram-512": 512, "flex-quad-512": 512, "flex-quad-wide-v1": 512}


def valid_engine(profile, engine):
    count = 4 if profile in ("flex-quad-512", "flex-quad-wide-v1") else 1 if profile == "legacy-v1" else 2
    return type(engine) is int and 0 <= engine < count


class LoaderError(RuntimeError):
    pass


class Loader:
    def __init__(self, tt, design, sleep_ms, *, board_identity,
                 sdk_revision=None, exclusive_controls=False,
                 compatible_board=False, ack_clocks=16,
                 hardware_profile=None, design_profile=None, engine=0,
                 pin_mapping=None, writable_mask=None,
                 program_verification=None):
        if not isinstance(board_identity, str) or not board_identity.strip():
            raise LoaderError("explicit board/shuttle identity is required")
        if isinstance(ack_clocks, bool) or not isinstance(ack_clocks, int) or not 4 <= ack_clocks <= 256:
            raise LoaderError("ACK bound must be 4 through 256 manual clocks")
        if hardware_profile is None:
            raise LoaderError("explicit hardware_profile and matching design_profile are required")
        if hardware_profile not in ("legacy-v1", "flex-v2") + ROUTED_PROFILES:
            raise LoaderError("unknown hardware profile")
        if design_profile != hardware_profile:
            raise LoaderError("declared design profile must match controller hardware profile")
        if program_verification is None:
            program_verification = "identity-readback-v1" if hardware_profile in ROUTED_PROFILES else "ack-only"
        if program_verification not in ("ack-only", "identity-readback-v1"):
            raise LoaderError("unknown program verification mode")
        if program_verification == "identity-readback-v1" and hardware_profile not in ROUTED_PROFILES:
            raise LoaderError("instruction readback requires flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1 diagnostic hardware")
        if hardware_profile in ("flex-quad-512", "flex-quad-wide-v1") and program_verification != "identity-readback-v1":
            raise LoaderError("banked uploads require identity-readback-v1")
        if not valid_engine(hardware_profile, engine):
            raise LoaderError("invalid engine for hardware profile")
        if hardware_profile in ROUTED_PROFILES:
            from routing_host import validate_routes
            try:
                pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
            except ValueError as error:
                raise LoaderError(str(error))
        elif pin_mapping is not None or writable_mask is not None:
            raise LoaderError("pin declarations require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        self.pin_mapping, self.writable_mask = pin_mapping, writable_mask
        self.program_verification = program_verification
        self._clear_verification()
        self.hardware_profile, self.engine_index = hardware_profile, engine
        self.pico_mask = 0 if hardware_profile != "legacy-v1" else 7
        self.protocol_shift = (engine % 2) * 4 if hardware_profile != "legacy-v1" else 4
        self.status_mask = 0xE0 if hardware_profile != "legacy-v1" else 0xF0
        self.running_mask = 0x20 if hardware_profile != "legacy-v1" else 0x10
        self.error_mask = 0x80 if hardware_profile != "legacy-v1" else 0xC0
        self._link = None
        self.tt, self.sleep_ms, self.design = tt, sleep_ms, design
        self.ack_clocks, self.board_identity = ack_clocks, board_identity
        self.prepared = False
        try:
            self.startup_record = prepare(tt, design, sleep_ms,
                sdk_revision=sdk_revision, exclusive_controls=exclusive_controls,
                compatible_board=compatible_board, hardware_profile=hardware_profile,
                design_profile=design_profile, pin_mapping=pin_mapping, writable_mask=writable_mask)
        except StartupError as error:
            # prepare already owns safe startup cleanup; do not repeat reset.
            raise LoaderError(str(error)) from error
        self.request = 0
        self.prepared = True
        self.commands = 0
        try:
            for index in range(0 if hardware_profile != "legacy-v1" else 3, 8):
                pin = getattr(tt.pins, "uio%d" % index)
                pin.mode = tt.pins.IN
                pin.pull = None
            self._ownership()
            self._new_link()
        except BaseException as error:
            self._recover(error)

    def _ownership(self):
        tt = self.tt
        if not self.prepared:
            raise LoaderError("new startup is required after a loader failure")
        if tt.shuttle.enabled is not self.design:
            raise LoaderError("selected project changed")
        if tt.mode != 1 or tt.is_auto_clocking or tt.clk() != 0 or tt.rst_n() != 1:
            raise LoaderError("manual clock/reset ownership changed")
        if tt.apply_configs or (tt.manual_project_clock is not None and tt.manual_project_clock.monitoring):
            raise LoaderError("automatic configuration/manual clock monitor enabled")
        if int(tt.uio_oe_pico.value) != self.pico_mask:
            raise LoaderError("Pico drive mask does not match hardware profile")
        if not all(getattr(tt.pins, "uio%d" % i).mode == tt.pins.IN and getattr(tt.pins, "uio%d" % i).pull is None for i in range(0 if self.hardware_profile != "legacy-v1" else 3, 8)):
            raise LoaderError("ACK/protocol input direction or pull changed")
        if not all(getattr(tt.pins, "ui_in%d" % i).mode == tt.pins.OUT for i in range(8)):
            raise LoaderError("loader data ownership changed")

    def _new_link(self):
        self._clear_verification()
        if self.hardware_profile != "legacy-v1":
            if self.hardware_profile == "flex-quad-wide-v1":
                from diagnostic_host import WideLink as Link
            elif self.hardware_profile == "flex-quad-512":
                from diagnostic_host import QuadLink as Link
            elif self.hardware_profile == "flex-sram-512":
                from diagnostic_host import SramLink as Link
            elif self.hardware_profile == "flex-v3":
                if self._diagnostic_mode():
                    from diagnostic_host import Link
                else:
                    from routing_host import Link
            else:
                from flex_host import Link
            self._link = Link(self._write_ui, self._read_uo, self._advance, self.ack_clocks)

    def _write_ui(self, value):
        self._ownership()
        self.tt.ui_in.value = value

    def _read_uo(self):
        self._ownership()
        return int(self.tt.uo_out.value)

    def _advance(self, clocks):
        for _ in range(clocks):
            self._cycle()

    def select_engine(self, engine, *, pin_mapping=None, writable_mask=None):
        """Serialize full operations through this one shared controller/link."""
        if not valid_engine(self.hardware_profile, engine):
            raise LoaderError("invalid engine for hardware profile")
        if self.hardware_profile in ROUTED_PROFILES:
            from routing_host import validate_routes
            try:
                pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
            except ValueError as error:
                raise LoaderError(str(error))
            self.pin_mapping, self.writable_mask = pin_mapping, writable_mask
        elif pin_mapping is not None or writable_mask is not None:
            raise LoaderError("pin declarations require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        self._clear_verification()
        self.engine_index = engine
        self.protocol_shift = (engine % 2) * 4 if self.hardware_profile != "legacy-v1" else 4
        if self._link is not None:
            try:
                return self._link.engine(engine).status()
            except BaseException as error:
                self._recover(error)

    def configure_pins(self, pin_mapping=None, writable_mask=None):
        """Configure only the already-stopped selected engine; never STOP a peer.

        Omitting both arguments applies the constructor/selection declaration.
        A successful explicit change replaces that physical wiring declaration.
        PAUSE remains running. STOP/CLEAR retain routes; reset restores defaults.
        """
        if self.hardware_profile not in ROUTED_PROFILES:
            raise LoaderError("configurable pins require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        from routing_host import validate_routes, CommandRejected
        if pin_mapping is None and writable_mask is None:
            pin_mapping, writable_mask = self.pin_mapping, self.writable_mask
        try:
            pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
            result = self._link.engine(self.engine_index).configure_pins(pin_mapping, writable_mask)
        except (ValueError, CommandRejected) as error:
            # A command/state rejection keeps framing valid, including ownership
            # conflicts. Explicit selected STOP can clear a rejected commit.
            raise LoaderError(str(error))
        except BaseException as error:
            self._recover(error)
        self.pin_mapping, self.writable_mask = pin_mapping, writable_mask
        return result

    def read_routes(self):
        if self.hardware_profile not in ROUTED_PROFILES:
            raise LoaderError("configurable pins require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
        try:
            return self._link.engine(self.engine_index).read_routes()
        except BaseException as error:
            self._recover(error)

    def _routing_receipt(self):
        if self.hardware_profile not in ROUTED_PROFILES:
            return {}
        actual = self.read_routes()
        if actual['mapping'] != self.pin_mapping or actual['writable_mask'] != self.writable_mask:
            raise LoaderError("active routes differ from declared wiring; configure stopped engine first")
        return dict(pin_mapping=list(self.pin_mapping), writable_mask=self.writable_mask)

    def _event_mask(self):
        return 1 << self.pin_mapping[2] if self.hardware_profile in ROUTED_PROFILES else 4 << self.protocol_shift

    def _diagnostic_mode(self):
        return getattr(self, "program_verification", "ack-only") == "identity-readback-v1"

    def _clear_verification(self):
        self._verified_words = self._verification = None

    def _diagnostic_engine(self):
        if not self._diagnostic_mode():
            raise LoaderError("select program_verification='identity-readback-v1' at startup")
        return self._link.engine(self.engine_index)

    def _diagnostic_call(self, method, *args):
        from flex_host import CommandRejected
        target = self._diagnostic_engine()
        try:
            return getattr(target, method)(*args)
        except (ValueError, CommandRejected) as error:
            if not self._link.valid:  # A callback failed inside an unfinished frame.
                self._recover(error)
            self._clear_verification()
            raise LoaderError(str(error))
        except BaseException as error:
            self._recover(error)

    def identify(self):
        """Read circuit identity; this does not measure a board or its clock."""
        return self._diagnostic_call("identify")

    def read_instruction(self, address):
        """Read data and validity from an already-stopped selected engine."""
        return self._diagnostic_call("read_instruction", address)

    def verify_program(self, words):
        """Verify every instruction slot and authorize this selected image for START."""
        words = self._program_words(words)
        self._clear_verification()
        receipt = self._diagnostic_call("verify_program", words)
        self._verified_words, self._verification = words, receipt
        return receipt

    def _verification_receipt(self):
        mode = getattr(self, "program_verification", "ack-only")
        result = {"program_verification": mode}
        if self._diagnostic_mode():
            if self._verification is None or self._verified_words is None:
                raise LoaderError("successful instruction readback is required before START")
            for key in ("words_verified", "slots_verified", "invalid_tail_verified"):
                result[key] = self._verification[key]
            result["identity"] = dict(self._verification["identity"])
            result["hardware_identity"] = dict(self._verification["identity"])
        return result

    def _recover(self, error):
        """Invalidate first; interruptions propagate without resetting a peer."""
        self.prepared = False
        self._clear_verification()
        if self._link is not None:
            self._link.valid = False
        if hasattr(self, 'image'):
            self.image = None
        if hasattr(self, 'event'):
            self.event = None
        if self.hardware_profile != "legacy-v1":
            failures = []
            try:
                self.tt.uio_oe_pico.value = 0
            except BaseException as release_error:
                if not isinstance(error, Exception):
                    raise error
                if not isinstance(release_error, Exception):
                    raise
                failures.append(str(release_error))
            if not isinstance(error, Exception):
                raise error
            raise LoaderError("loader failed: %s; link invalid; shared clock policy unchanged, no global reset issued; Pico release errors: %s; explicitly close before a new startup" % (error, failures))
        try:
            failures = _shutdown(self.tt)
        except BaseException:
            if not isinstance(error, Exception):
                raise error
            raise
        if not isinstance(error, Exception):
            raise error
        raise LoaderError("loader failed: %s; cleanup errors: %s" % (error, failures))

    def _cycle(self):
        self._ownership()
        self.tt.clk(1)
        self.sleep_ms(1)
        self.tt.clk(0)
        self.sleep_ms(1)

    def step(self, clocks):
        """Advance an isolated smoke-test program; clock remains parked LOW."""
        if isinstance(clocks, bool) or not isinstance(clocks, int) or not 0 <= clocks <= 100000:
            raise LoaderError("step count must be 0 through 100000")
        fault = False
        try:
            for _ in range(clocks):
                self._cycle()
                if int(self.tt.uo_out.value) & self.error_mask:
                    if self.hardware_profile == "legacy-v1":
                        raise LoaderError("program fault or loader error")
                    fault = True
                    break
        except BaseException as error:
            self._recover(error)
        if fault:
            # An execution fault releases the selected engine, not the shared
            # loader handshake. Retain the link for STOP/reload and the peer.
            raise LoaderError("program fault or loader error; selected STOP is available")

    def _command(self, command, value):
        if command in (1, 2) or (command == 3 and value == 2):
            self._clear_verification()
        if self.hardware_profile != "legacy-v1":
            from flex_host import CommandRejected
            try:
                self._ownership()
                self._link._command(self.engine_index, command, value)
                self.commands += 1
                return
            except CommandRejected as error:
                # The ACK completed. Keep the shared link available for a
                # selected-engine STOP without interrupting the running peer.
                raise LoaderError(str(error))
            except BaseException as error:
                self._recover(error)
        try:
            self._ownership()
            if (int(self.tt.uio_out.value) >> 3 & 1) != self.request:
                raise LoaderError("ACK does not match previous request")
            # Stable data/command precede the toggled REQ by a complete clock.
            self.tt.ui_in.value = value
            self.tt.uio_in.value = command << 1 | self.request
            self._cycle()
            self.request ^= 1
            self.tt.uio_in.value = command << 1 | self.request
            for _ in range(self.ack_clocks):
                self._cycle()
                if (int(self.tt.uio_out.value) >> 3 & 1) == self.request:
                    if int(self.tt.uo_out.value) & self.error_mask:
                        raise LoaderError("ASIC rejected command or program faulted")
                    self.commands += 1
                    return
            raise LoaderError("ACK timeout after %d manual clocks" % self.ack_clocks)
        except BaseException as error:
            self._recover(error)

    def stop(self):
        self._command(3, 0)
        try:
            if int(self.tt.uo_out.value) & (0xE0 if self.hardware_profile != "legacy-v1" else 0x70):
                raise LoaderError("STOP did not leave the core idle")
        except BaseException as error:
            self._recover(error)

    def _program_words(self, words):
        """Freeze a bounded, validated image before allocating a tuple or doing I/O."""
        capacity = PROGRAM_WORDS[self.hardware_profile]
        error = "program requires 1 through %d unsigned 16-bit words" % capacity
        if isinstance(words, (list, tuple)):
            if not 1 <= len(words) <= capacity:
                raise LoaderError(error)
        else:
            bounded = []
            for word in words:
                if len(bounded) == capacity:
                    raise LoaderError(error)
                bounded.append(word)
            words = bounded
        if not words or any(isinstance(w, bool) or not isinstance(w, int) or not 0 <= w <= 65535 for w in words):
            raise LoaderError(error)
        return tuple(words)

    def replace(self, words):
        """Validate completely, STOP, CLEAR, address zero, then load low/high.

        A short program leaves every unwritten word invalid. Diagnostic mode
        identifies before writes and verifies all slots; ack-only mode retains
        the legacy ACK/behavior contract. Neither mode starts execution.
        """
        words = self._program_words(words)
        if not self._diagnostic_mode() and any(0x8100 <= word <= 0x811f for word in words):
            raise LoaderError('edge-shift-v1 requires identity-readback-v1 before upload')
        self._clear_verification()
        verification = None
        if self._diagnostic_mode():
            verification = self._diagnostic_call("replace_verified", words)
        else:
            self.stop()
            self._command(3, 2)
            self._command(0, 0)
            for word in words:
                self._command(1, word & 255)
                self._command(2, word >> 8)
        receipt = {"words_loaded": len(words), "board_identity_declared": self.board_identity,
                "sdk_revision_declared": SDK_REVISION, "clock": "manual_low",
                "hardware_profile": self.hardware_profile, "engine": self.engine_index}
        receipt.update(self._routing_receipt())
        if verification is not None:
            self._verified_words, self._verification = words, verification
        receipt.update(self._verification_receipt())
        return receipt

    def replace_verified(self, words):
        """Explicit verified upload; requires diagnostic mode and never STARTs."""
        self._diagnostic_engine()
        return self.replace(words)

    def start(self):
        self._verification_receipt()
        self._routing_receipt()
        self._command(3, 1)

    def close(self):
        """Invalidate, assert reset, then park the clock and release Pico pins.

        If reset fails, leave the clock unchanged: stopping a live core could
        strand driven outputs and prevent its watchdog from expiring.
        """
        self.prepared = False
        self._clear_verification()
        if self._link is not None:
            self._link.valid = False
        failures = _shutdown(self.tt)
        if failures:
            raise LoaderError('controller invalidated; shutdown incomplete: %s' % failures)
        return dict(state="closed", hardware_profile=self.hardware_profile)
