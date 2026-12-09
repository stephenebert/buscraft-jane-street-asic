# MAX31855 application migration to 40 MHz

This additive experiment keeps the existing sensor studies and 20 MHz defaults
unchanged. It compares the frozen core at 20 MHz with the byte-operation core
at 40 MHz. Both use the current production assembler's unchanged base ISA.

The application keeps its 156.25 kHz SPI contract and 156,250-baud peer UART.
UART waits change from 128 to 256 core clocks. The sensor LIMIT changes from
64 to 128 units, preserving an 819.2 us watchdog; separate stalled-clock probes
observe its actual expiry and output release. The larger controller's 24 ms
P2 deadline is a different contract and is not used for this sensor program.

The plan contains 30 real Linux boots: eight constant profiles and seven
persistent-stream/read-error cases at each clock. It checks direct sysfs reads,
raw scans, numerical scale, individual and combined fault labels, malformed
frames, recovery, EAGAIN/EINTR retries, fatal reads, buffer cleanup and trigger
detachment. A capable scale-only generic example remains a negative control for
fault-labelled output. Kernel, virtual SPI controller and repaired helper sources
are pinned cached dependencies. The current specialized application, guests and
read wrapper are compiled afresh; earlier cached specialized binaries omit later
CLI/lifecycle fixes and are not substituted for the current application.

`run.py` uses the existing guest/stream recipes with a separate clock-aware
bridge. Its copied bridge source remains unchanged; its dependencies select the
requested core, UART program and watchdog explicitly. The derived fixture records
every rising project-clock edge in picoseconds. `audit.py` checks full 25/50 ns
cadence and capture coverage, compiled input identities, actual SPI timing,
public-pin replies, real kernel/application output and booted bytes. `controls.py`
rejects misleading copies without altering original traces.

Run inside the pinned local Linux runtime from the repository root, mounting
cached dependencies read-only. Use a fresh output directory:

```sh
python experiments/max31855_clock40/run.py \
  --input-binaries /prepared/max31855-faults/after/binaries \
  --scale-build /prepared/max31855-scale/utility \
  --scale-utility /prepared/max31855-scale/utility/iio_generic_buffer \
  --output build/max31855-clock40-fresh
python experiments/max31855_clock40/audit.py \
  --input build/max31855-clock40-fresh --output build/max31855-clock40-audit.json
python experiments/max31855_clock40/controls.py \
  --input build/max31855-clock40-fresh --output build/max31855-clock40-controls
```

The dependency paths name existing qualified Linux/MAX31855 packets, not files
supplied by a fresh checkout. The runner rejects changed kernel/helper inputs.
It requires the local Linux runtime with GCC, static BusyBox, QEMU ARM, cpio,
Python and Icarus described in the original MAX31855 Linux guide. No network
or GitHub Actions is needed for this run. Run the small local checks with
`python3 -B -m unittest experiments.max31855_clock40.test_clock40`.

The fixture reloads constant replies through the public loader between complete
transfers while UART continues. It is not an autonomous conversion model. Chip
time freezes during guest/IPC waits. These are functional RTL tests without SDF,
analog sensor behavior, physical board timing, package or silicon measurements.
