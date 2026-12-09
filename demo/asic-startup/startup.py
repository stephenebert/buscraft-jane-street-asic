"""Explicit-call startup for the reviewed Tiny Tapeout SDK; import does no IO.

This is a controller sequence, not a reset circuit or hardware certificate.
Read README.md before supplying a real, already-created DemoBoard instance.
"""

SDK_REVISION = "d485c7a9986336024e35d790568fca33be1c5665"
RESET_CLOCKS = 10
IDLE_CLOCKS = 3
SETTLE_MS = 1


class StartupError(RuntimeError):
    pass


def _shutdown(tt):
    """Best effort; release Pico pins even if a cleanup callback is interrupted.

    Never change the clock after a failed reset callback. Propagate the first
    operator interruption only after all permitted cleanup has been attempted.
    """
    failures = []
    interruption = None
    try:
        tt.reset_project(True)
    except BaseException as error:
        failures.append('reset: %s; clock left unchanged' % error)
        if not isinstance(error, Exception):
            interruption = error
    else:
        for name, action in (
            ('clock stop', lambda: tt.clock_project_stop()),
            ('clock ownership', lambda: tt.pins.project_clk_driven_by_RP2(True)),
            ('clock low', lambda: tt.clk(0)),
        ):
            try:
                action()
            except BaseException as error:
                failures.append('%s: %s' % (name, error))
                if interruption is None and not isinstance(error, Exception):
                    interruption = error
    try:
        tt.uio_oe_pico.value = 0
    except BaseException as error:
        failures.append('Pico release: %s' % error)
        if interruption is None and not isinstance(error, Exception):
            interruption = error
    if interruption is not None:
        raise interruption
    return failures


def prepare(tt, design, sleep_ms, *, sdk_revision=None,
            exclusive_controls=False, compatible_board=False,
            hardware_profile=None, design_profile=None,
            pin_mapping=None, writable_mask=None):
    """Leave a selected, reset project idle with an actively driven LOW clock.

    design is the SDK Design object, not a project-name string. The declarations
    are operator assertions, not detected hardware facts.
    No program is loaded and no START is sent. Automatic configuration and
    software manual-clock monitoring remain disabled after success.
    """
    if hardware_profile is None:
        raise StartupError("explicit hardware_profile and matching design_profile are required")
    if hardware_profile not in ("legacy-v1", "flex-v2", "flex-v3", "flex-sram-512", "flex-quad-512", "flex-quad-wide-v1"):
        raise StartupError("unknown hardware profile")
    if design_profile != hardware_profile:
        raise StartupError("declared design profile must match controller hardware profile")
    if hardware_profile in ("flex-v3", "flex-sram-512", "flex-quad-512", "flex-quad-wide-v1"):
        from routing_host import validate_routes
        try:
            pin_mapping, writable_mask = validate_routes(pin_mapping, writable_mask)
        except ValueError as error:
            raise StartupError(str(error))
    elif pin_mapping is not None or writable_mask is not None:
        raise StartupError("pin declarations require flex-v3, flex-sram-512, flex-quad-512 or flex-quad-wide-v1")
    pico_mask = 7 if hardware_profile == "legacy-v1" else 0
    if sdk_revision != SDK_REVISION:
        raise StartupError("review the actual SDK revision before control")
    if exclusive_controls is not True or compatible_board is not True:
        raise StartupError("confirmed board and exclusive signal ownership required")
    if tt.mode != 1:  # RPMode.ASIC_RP_CONTROL at the pinned SDK revision.
        raise StartupError("DemoBoard must already be in ASIC_RP_CONTROL mode")
    if not callable(sleep_ms):
        raise StartupError("an explicit millisecond delay function is required")

    def check(condition, message):
        if not condition:
            raise StartupError(message)

    def clocks(count):
        for _ in range(count):
            tt.clk(1)
            sleep_ms(SETTLE_MS)
            tt.clk(0)
            sleep_ms(SETTLE_MS)

    def loader_idle():
        tt.uio_oe_pico.value = 0
        tt.uio_in.value = 0
        tt.ui_in.value = 0
        # ASIC_RP_CONTROL may have skipped a UI pin that originally read HIGH.
        # Establish each direction explicitly after external ownership checks.
        for index in range(8):
            pin = getattr(tt.pins, "ui_in%d" % index)
            check(pin() == 0, "loader data pin is not quiescent")
            pin.mode = tt.pins.OUT
            check(pin.mode == tt.pins.OUT, "loader data direction was not set")
        check(tt.ui_in.value == 0, "loader data did not read zero")
        for index in range(0 if hardware_profile != "legacy-v1" else 3, 8):
            pin = getattr(tt.pins, "uio%d" % index)
            pin.mode = tt.pins.IN
            pin.pull = None
        tt.uio_oe_pico.value = pico_mask
        check(tt.uio_oe_pico.value == pico_mask, "loader request/command directions were not set")
        check(tt.uio_in.value & pico_mask == 0, "request/command not quiescent")

    try:
        monitor = tt.manual_project_clock
        if monitor is not None:
            monitor.monitoring = False
        # The SDK selection callback otherwise may pulse reset with no clock,
        # or start configured PWM while this sequence expects a parked clock.
        tt.apply_configs = False
        tt.reset_project(True)
        tt.clock_project_stop()
        # stop() relinquishes ownership; explicitly retake it and park LOW.
        tt.pins.project_clk_driven_by_RP2(True)
        tt.clk(0)
        sleep_ms(SETTLE_MS)
        loader_idle()
        check(tt.shuttle.enable(design) is True, "project selection failed")
        sleep_ms(SETTLE_MS)
        check(not tt.is_auto_clocking and tt.clk() == 0, "clock not parked LOW")
        check(tt.rst_n() == 0, "reset was not asserted after selection")
        # enable() calls disable()->safe_bidir(), releasing every UIO pin.
        # Restore the loader after selection, before even the reset clocks.
        loader_idle()
        sleep_ms(SETTLE_MS)
        # Compatible with both the historical baseline and qualified-reset ASIC.
        clocks(RESET_CLOCKS)
        tt.reset_project(False)  # Only while clock LOW; no live-clock release.
        sleep_ms(SETTLE_MS)
        check(tt.rst_n() == 1, "reset remains asserted")
        # The first two release/reset the qualified ASIC; the third stays idle.
        # REQ remains zero throughout, as required by both startup contracts.
        clocks(IDLE_CLOCKS)
        check(tt.uo_out.value == 0, "project did not remain idle")
        check((int(tt.uo_out.value) & 1 if hardware_profile != "legacy-v1" else int(tt.uio_out.value) & 8) == 0, "ACK did not remain zero")
        check(tt.uio_in.value & pico_mask == 0, "request/command changed during startup")
        check(tt.ui_in.value == 0 and all(getattr(tt.pins, "ui_in%d" % i).mode == tt.pins.OUT
                                        for i in range(8)), "loader data ownership changed")
        check(tt.uio_oe_pico.value == pico_mask, "unexpected RP bidirectional drive")
        check(not tt.is_auto_clocking and tt.clk() == 0, "clock ownership changed")
    except BaseException as error:
        # Best effort only: a broken SDK/connection cannot promise cleanup.
        try:
            failures = _shutdown(tt)
        except BaseException:
            if not isinstance(error, Exception):
                raise error
            raise
        if not isinstance(error, Exception):
            raise
        raise StartupError("startup failed: %s; cleanup errors: %s" % (error, failures))
    receipt = {"status": "prepared_clock_low", "reset_clocks": RESET_CLOCKS,
            "idle_clocks": IDLE_CLOCKS, "settle_ms": SETTLE_MS,
            "sdk_revision_declared": sdk_revision, "hardware_profile": hardware_profile,
            "design_profile_declared": design_profile}
    if hardware_profile in ("flex-v3", "flex-sram-512", "flex-quad-512", "flex-quad-wide-v1"):
        receipt.update(pin_mapping=list(pin_mapping), writable_mask=writable_mask)
    return receipt
