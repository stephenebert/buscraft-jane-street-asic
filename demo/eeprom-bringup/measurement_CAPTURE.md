# Passive measurement and host probe preparation

These are separate firmware images and an offline decoder. They do not replace
or modify the existing EEPROM experiment, Pico firmware or FPGA image. No
acquisition, clock calibration or board acceptance follows from compilation or
the synthetic tests below.

| Profile / target | Inputs | Configured sample rate | Buffer / window |
| --- | --- | --- | --- |
| `recorder8` / `eeprom_measurement_recorder` | GP0 SDA, GP1 SCL, GP2 trigger, GP3 FPGA probe, GP4 controller DONE, GP5 host request, GP6 ACK, GP7 reset_n | 120 MHz / 6 / 2 = 10 Msamples/s | 40,000 words, 160,000 bytes, 160,000 samples, 16 ms |
| `host-probe` / `eeprom_host_probe` | GP28 FPGA probe; PIO waits on the host's reset GP20 | 120 MHz / 3 / 2 = 20 Msamples/s | 1,000 words, 4,000 bytes, 32,000 samples, 1.6 ms |

Both targets use `measurement_capture.c`, its header, and generated
`measurement_capture.pio.h`. Their respective entry points are
`measurement_recorder_main.c` and `probe_main.c`. Link Pico standard library,
USB stdio, PIO, DMA and clocks; **disable UART stdio**. Both firmware images
configure 120 MHz before acquisition. The eight-channel sampler uses 160,000
bytes of static SRAM; retain the actual linker memory report in build evidence.

The sampler claims one PIO0 state machine, its relative IRQ flag, four PIO
instructions and one DMA channel. It never sends a PIO output, side-set or
pin-direction instruction. All sampled GPIOs are SIO inputs with pulls disabled;
PIO input observation does not need the PIO output function selected. The probe
profile configures **only GP28**, never GP29. Its separate trigger GPIO20 remains
a host output. The recorder configures GP0 through GP7 as inputs, including its
external trigger; it drives none of those wires.

## Finite acquisition and timing limits

The program is `WAIT 1 GPIO`, `IN PINS`, `JMP X--` back to IN, and terminal
`IRQ WAIT ... REL`. CPU setup loads X with sample-count minus one. It patches
only the wait GPIO and input width before loading the program. Each sample
takes two instruction cycles, with integer clock division. There is no
fractional-divider modulation. Autopush packs four eight-bit samples or
32 one-bit samples per word; the earliest sample occupies the least significant
bits. DMA writes finite, sequential, 32-bit words without wrapping. The PIO
halts after the final sample even if CPU service is delayed.

DMA remaining count and write address both advance after completed writes.
Taking their smaller completed prefix and applying CPU/compiler barriers avoids
reading a partial word. The buffer must remain aligned, allocated and owned by
one core. RXSTALL is sticky: even one FIFO stall invalidates timing. Full
acceptance requires terminal PIO IRQ, full DMA completion and zero loss flags.
An intentional stop preserves only an already committed prefix. DMA abort uses
the SDK's BUSY criterion with a 100 us guard; failure marks DMA loss, and the
buffer remains allocated. No DMA interrupt is enabled. A CPU wait ends after
30 seconds without trigger, or the nominal acquisition duration plus 1 ms after
observing trigger/first data. These are software limits, not measured latency.

The trigger must be low during arm. Sampling begins **after** WAIT observes it
high: there are no pretrigger samples and no recorded triggering edge. A first
sample with trigger high is an initial level, not an edge at time zero. The
decoder deliberately leaves trigger-to-DONE absolute latency unavailable and
reports sample-zero-to-DONE instead. Later trigger transitions are recorded.

Input synchronizers remain enabled. The two synchronization stages, asynchronous
phase, WAIT instruction phase and sample quantization affect onset and edge
timestamps. A preparation model may reserve 200 ns uncertainty for the 10 MHz
recorder and 100 ns for the 20 MHz probe capture, but these allowances are **not
measured bounds** and do not bound analog metastability. GPIO propagation and
actual oscillators require physical checks. Different Picos have different
sample phases and clock errors. A nominal 10 or 20 MHz field is configuration
metadata, not a calibrated instrument certificate.

The FPGA probe's expected nominal frequency is 1 MHz. Its period in samples
tests a relative clock ratio; it cannot establish absolute frequency if both
clocks share an unknown error. Reset or lock loss may truncate the last probe
pulse, which is expected. The decoder retains every rise, fall and inter-rise
period, including long gaps. Its descriptive active windows split on gaps
longer than four nominal probe periods; the unsplit periods remain available.
Request/ACK timing is derived from sampled toggles, not USB messages. Sampling
does not certify analog rise time or narrowly spaced GPIO setup/hold limits.

## Host calibration procedure implemented in firmware

`probe_main.c` asserts GP20 reset low first. Host data GP0..7, request GP8,
command GP9/10 and trigger GP21 are initialized and held low. GP28 is an input
without pulls. The image performs no loader writes or ASIC program execution.
After USB `a`, it holds reset for another 1 ms, arms while reset is low, prints
and flushes ARMED, disables CPU interrupts, and raises reset. The sample window
is 1.6 ms. On completion, timeout or loss, all host outputs including reset
return low before interrupts are restored and before any data is exported.
The frame includes GPIO level and output-enable snapshots at cleanup. A missing
probe is retained as data, not treated as successful calibration by the decoder.

This checks the host's sampling timebase separately from the recorder. It does
not directly measure firmware instruction latency, GPIO service latency or USB
timing. The normal host firmware is a different image; its performance still
requires the complete recorder-observed trial.

## USB framing and decoder API

The collector first fully opens all serial ports, including their input-purge
steps, then sends literal `?` once to each port. Each image waits for that query
before printing its metadata line; there is no unsolicited connection banner.
An `a` or any other character received before `?` is ignored. Querying does not
arm capture, release reset or change host outputs. The metadata lines are:

```text
EEPROM_MEASUREMENT_PREPARATION profile=recorder8 sample_hz=10000000 sample_bits=8 sample_base_gpio=0 trigger_gpio=2 words=40000
EEPROM_MEASUREMENT_PREPARATION profile=host-probe sample_hz=20000000 sample_bits=1 sample_base_gpio=28 trigger_gpio=20 words=1000
```

Only the line for the running image is printed. After reading and validating
all metadata, sending literal `a` arms that image. The recorder requires idle
SDA/SCL and low trigger; it then waits for
the external trigger. The host-probe image releases its reset trigger itself.
Both acknowledge arm with `ARMED eeprom-measurement-v1`. No formatted output or
bulk USB serialization runs while sampling. The recorder retains background USB
interrupts; any DMA/FIFO service loss is checked rather than assumed absent.

After stopping, a single JSON line starts with `format=eeprom-measurement-v1`
and the profile. It declares status, completeness, word/sample/byte counts,
CRC32, loss/overflow, clock/divider/input configuration, nominal duration,
cleanup GPIO snapshots and an integer probe-ratio summary. It always states
`clock_measured=false`, `trigger_edge_recorded=false`, `input_sync_stages=2`,
and `packing=u32le-lsb-first`. Exactly `bytes` binary bytes follow, then a newline
and `END eeprom-measurement-v1` line. Text may use LF or CRLF. CRC32 is IEEE
reflected polynomial `0xedb88320`, initial/final XOR `0xffffffff`, over raw bytes.
In `recorder8`, each payload byte is one chronological eight-channel sample.

```sh
python3 demo/eeprom-bringup/measurement_decode.py --input saved-export.bin --output fresh-decode.json
python3 demo/eeprom-bringup/measurement_test.py --output build/measurement-synthetic-fresh
```

`read_capture(path)` returns validated `(header, payload)` or raises an error.
`audit_file(path)` returns a report with `status=accepted` or `rejected` and saves
descriptive signal/I2C analysis when possible. The command preserves rejection
reasons in a fresh JSON report. Framing validation caps the operator preamble,
checks the exact profile/count/CRC/END, and rejects duplicate or extra frames.
The operator preamble is preserved both as base64 and replacement-decoded text.
The firmware probe summary is independently recomputed from raw samples.

Decoded `signals` include initial levels, all edges with sample indices, and
rise/fall arrays. I2C segments retain START/repeated START/STOP, byte values,
each data-bit sample and ACK bit/sample. I2C anomalies are retained separately
as `i2c.valid=false`; they do not erase other channel evidence. Complete frames
with no I2C or probe activity may parse successfully. **Decoder acceptance is
not physical-trial acceptance.** The separate evaluator owns policy limits,
driver/model expectations, reset safety and calibration checks.

## Source grounding

The implementation uses Pico SDK commit
`079c6f39023649b154152db30f1d781e884879bc`. Its
[DMA register definitions](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2040/hardware_regs/include/hardware/regs/dma.h)
define completion semantics for remaining count and write address. Its
[PIO API](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pio/include/hardware/pio.h)
documents input paths independent of GPIO output muxing; its
[DMA API](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_dma/include/hardware/dma.h)
documents the E13 abort issue. The
[RP2040 datasheet](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf)
§3.4 and §3.5 describe instruction sequencing, synchronization and clock division.
These are source-grounded mechanisms, not measurements of an attached board.
