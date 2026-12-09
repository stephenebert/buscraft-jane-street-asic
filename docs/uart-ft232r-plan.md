# A second practical task: FT232R 3-Mbaud UART reception

September 26, 2026. Declared before model or RTL execution of these programs.

## Selection and evidence

Choose reception of a single command byte in the FT232R's documented
noninverted 3-Mbaud, 8-data-bit, no-parity, one-stop-bit mode. This is a
published adapter setting, independent of the earlier synthetic SPI task.
The unchanged core runs at 20 MHz: a nominal bit spans 20/3 core periods.

The manufacturer [FT232R datasheet v2.15, April 4, 2019](https://www.ftdichip.cn/Support/Documents/DataSheets/ICs/DS_FT232R.pdf)
specifies the mode on page 1, the oscillator/multiplier/baud generator on
pages 13–14, and 11.98/12.00/12.02 MHz internal oscillator limits in Table
5.14 on page 17. The note identifies ±1667 ppm. The downloaded PDF has
SHA256 `27dd8faaa79c9f61c8d03beb9d0e1d1f1b228aa37ea42294442edd487547fbd0`.

The derived baud endpoints are 2.995 and 3.005 Mbaud. Exact bit periods are
200000/599 ns, 1000/3 ns and 200000/601 ns. Treating each frame as constant
baud is an explicit digital modeling assumption: the source supplies no UART
edge-jitter bound. FTDI's separate ±3% divisor-selection advice is not an
oscillator tolerance and is not used here. The ASIC's core clock is ideal.

Two other independent proposals were screened before execution: a target-side
SWD transaction adds request/turnaround/ACK/data/parity scope; a DS18B20 power
supply query has generous timing and a competent ordinary bit-banged routine
is likely sufficient. UART gives the smallest source-grounded continuation
of the existing diagnostic workflow. No claim of novel UART timing follows.

## Frozen task and comparison

Receive one isolated frame on P0, retain every possible received byte for
public host readback, check start and stop, complete paused without fault,
and never drive any protocol pin. Load/rearm/read back through public host
pins; no host assistance during reception. The peer stays idle after this
frame. This is command capture, not sustained-stream reception or buffering.

The ordinary comparator is the existing `uart_rx_program(7)` generator,
using the nearest integer core-period count. Do not substitute period six
to make the baseline look worse. Static instruction counting places its
effective source samples at c+(10+7i)T, i=0..7, and stop at c+66T; c is the
first core edge at or after the start transition. This may be late near the
fast-clock endpoint or may mistake following idle for the stop bit.
These offsets identify the raw input history consumed; instruction retirement
occurs two core periods later. Baseline failures are observations, not reasons
to reject the experiment. Require the repair to satisfy every obligation.

Try the smallest ordinary manual repair first: word 8 changes WAIT4
`0x2004` to WAIT3 `0x2003`, advancing only data and stop sampling by T.
The start check is unchanged. No fractional schedule is required unless
this repair fails. The frozen images are in
`experiments/uart_ft232r_programs.json`; the repair and baseline each have
16 words and retain the existing watchdog. The negative-control image
replaces the repair's stop-check branch with an unconditional jump to success.

Do not change the baud rate, tolerance, peer waveform, data coverage or
required behavior after seeing the outcome. Limit development to this repair
and, only if it fails, one separately recorded unrolled fractional schedule.
Do not change production RTL or the existing protocol generator.

## Matrix and independent validation

- Primary valid frames: all 256 bytes × three source-derived rates × 16
  start phases jT/16 × two launch offsets {32,47}T, for the baseline and
  repair: 24,576 transactions per image, 49,152 total.
- Bad stop: bytes {00,01,55,7F,80,A5,FE,FF} with the same rates, phases and
  offsets, for all three images: 2,304 cases. The entire stop bit is low,
  then the line returns to idle immediately. A correct receiver faults;
  the mutated stop check must demonstrate erroneous acceptance.
- Short start: low for one core period, then idle; all 16 phases and both
  offsets, for baseline and repair: 64 cases. Both must fault.
- Mutation positive control: the eight listed bytes, nominal rate, phase
  zero and both offsets: 16 valid frames must pass.

Total planned independent RTL observations: **51,536**. Observe until 64
core periods after the frame or short-pulse end. Keep exact rational source
times in the producer. The RTL simulator uses nearest-picosecond events;
audit that this rounding preserves each event's relationship to core capture
edges, including exact coincidences. Disclose the rounding and any failure
of that audit rather than silently changing a phase.

One additional, separately counted input-audit control uses the repair with
valid A5, nominal rate, phase T/16 and offset 32T. Shift symbol boundary 3 by
one core period while retaining the declared waveform. Its stimulus audit
must reject the discrepancy. It is excluded from compatibility measurements.

Use a standalone public-pin RTL bench, independent waveform construction
and a separate instruction model. Load each image once and STOP/START for
each case; preserve idle long enough to settle both synchronizer stages.
Stage host data/operation at least T before toggling request. Use resolved
pad feedback, observe output enables throughout, and read final status before
cleanup. Read RX only when paused or stopped. Record actual peer transitions
and case identities; do not pass predicted outcomes into the RTL fixture.

Compare all measured fields, exact waveform identity and complete-case
verdicts. Report valid-frame decoding, malformed-frame rejection and
ownership separately. Sampled RTL does not establish continuous timing
coverage. A separate instruction-schedule inequality may bound ideal
constant-rate timing over the whole published frequency interval; label
that as an analytical result and state its assumptions.

## Falsification and stopping rule

A single required valid frame decoded incorrectly, malformed frame accepted,
ownership violation or model/RTL disagreement defeats the proposed witness
or its evidence. The changed-stop-check image must pass its valid controls
and be rejected for accepting malformed frames. A mistimed-input control
must be detected by the independent stimulus audit before any compatibility
claim is made.

If the original image already passes, report that compatibility evidence and
stop; do not create a failure. If both permitted repairs fail, report unknown
and stop. Program failure never establishes a chip limit. There is no new
all-program impossibility claim for this task. Even a success establishes
neither new verification theory nor measured developer-effort savings.

Keep the earlier SPI result, physical evidence and all negative research.
Preserve the five unrelated I2C working files. Use local CPU tools only;
no SSH, board purchase, architecture expansion or public submission follows
from this experiment. Electrical levels, analog pads, jitter, metastability,
variable synchronizer latency and actual FT232R hardware remain unmeasured.
