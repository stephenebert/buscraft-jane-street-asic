# Experimental 40 MHz controller adoption

The supported controller default remains `supported-20mhz-v1`. The explicit
`experimental-40mhz-v1` profile lets new controller and Linux trials use the
candidate clock without reinterpreting previously collected 20 MHz evidence.
Physical timing margin and routed-circuit checks are separate evidence; this
document describes the controller contract, not a physical qualification.
The [local functional results](clock-profile-40mhz-results.md) record the
completed controller, MicroPython and Linux checks. The
[Linux reproduction guide](../experiments/clock40_adoption/README.md) describes
their execution and independent re-audit.

| Setting | Supported default | Experimental candidate |
| --- | --- | --- |
| Clock-profile identity | `supported-20mhz-v1` | `experimental-40mhz-v1` |
| Project frequency | 20,000,000 Hz | 40,000,000 Hz |
| Project period | 50 ns | 25 ns |
| Controller P2 observation deadline | 50,000 us | 24,000 us |
| Existing `LIMIT 4095` watchdog | 52,416 us | 26,208 us |
| Linux trigger-submission lease | 20 ms | 20 ms |
| Peer UART bit period | 128 cycles | 256 cycles |
| Peer UART external baud | 156,250 | 156,250 |

`demo/asic-bringup/clock_profiles.py` is the shared, MicroPython-compatible
contract. Controller construction validates the profile before startup I/O;
40 MHz requires explicit `hardware_profile="flex-v3"`. The SDK PWM frequency
readback must match the selected frequency and remains checked during use.
These clock-profile names are operator configuration, not hardware revision
readback. The tuple alone does not identify the connected circuit. The later
diagnostic revision separately supports circuit identity and stopped program
readback through explicit `program_verification="identity-readback-v1"`; it still
does not measure the clock or identify board voltage or wiring. See the
[adapter migration guide](../demo/asic-bringup/ADAPTER-MIGRATION.md).
Cycle-to-microsecond waits use ceiling division by 20 or 40 with the same 2 us
minimum. This preserves the default wait behavior and the public loader's
settling allowance while the project clock doubles.

The exact tuple `(clock_profile, frequency_hz, active_limit_us)` is carried in
new controller receipts. Experimental ARM must supply the matching tuple before
START; the host verifies it at description, ARM and FINISH. Unknown profiles,
numeric strings, booleans, floats, missing experimental fields and crossed
profiles cannot be accepted. Old 20 MHz receipts may omit the newly introduced
profile name and deadline fields; frequency must still match, and an ARM receipt
must still contain the existing 50,000 us deadline.

The 64-word MCP program remains unchanged, with requested-upload SHA-256
`fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04`.
The historical adoption experiment used ACK-only upload without instruction-memory
readback. That evidence retains its original circuit and scope. On the current
diagnostic circuit, explicit `program_verification="identity-readback-v1"`
identifies and verifies all 128 slots before ARM; frozen hardware remains supported
with explicit `ack-only` compatibility and no automatic fallback. The program's
LIMIT operand cannot be doubled beyond 4095, so the controller reduces its accepted active
window instead. It samples P2 locally before 24 ms and rejects an event observed
at exactly 24 ms, later, or after a stopped/faulted state. FINISH may be delayed
after a timely event; a later fault is reported without assigning its cause.

The 20 ms Linux lease covers trigger submission. It leaves no promised bound
on interrupt dispatch, I2C traffic or USB scheduling. Tests must retain an
in-lease trigger with late or missing P2 as an invalid-fixture control. A failed
fixture is not evidence of a driver regression. Likewise, a successful digital
trial is not evidence that every physical trial will meet the 24 ms window.

The pinned SDK's clock-selection source chooses a 120 MHz RP2040 clock for
20 MHz project output, but an 80 MHz RP2040 clock for 40 MHz output. Its even
divider selection makes an exact 40 MHz, nominal 50% duty request plausible;
it also means the CPU may be slower. A modeled facade access delay, Unix
MicroPython run, and SDK frequency property do not measure physical USB delivery
or monitoring responsiveness. Keep the current SDK ceiling and qualify the
real setup later if hardware becomes available.

The independent board benches must drive actual 25 ns project-clock periods
and verify raw timestamps for this profile. Preserving external SPI/I2C timing
requires doubling the corresponding project-cycle counts. A 128-cycle UART
program at 40 MHz would double baud, so the peer program uses 256 cycles; old
128-cycle traces are not 40 MHz evidence. This profile does not alter `src/*.v`.

Run the adapter and boundary controls from the repository root:

```sh
python3 -B -m pytest -q test/test_clock_profiles.py test/test_linux_host_clock_profile.py \
  test/test_controller_arm_failure.py test/test_controller_rejection_and_clock.py \
  experiments/linux_host_bridge/test_host.py test/test_linux_host_cleanup.py \
  test/test_linux_host_clock.py
```

These tests execute real controller and host Python with injected transports;
they check identity refusal before I/O, conversion boundaries, exact local
deadlines, late/no-event controls, separate lease rejection and unchanged default
behavior. They are not a Linux kernel execution, an RP2040 board run, or silicon
validation. Fresh RTL, MicroPython and full-driver evidence belongs to separately
bound experiments; no historical result is upgraded by this source change.
