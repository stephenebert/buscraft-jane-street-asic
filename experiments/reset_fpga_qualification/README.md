# Isolated reset candidate: FPGA qualification

This runner copies the existing generic and ULX3S wrappers and their complete
public-pin benches into a fresh output directory. It derives the same candidate
as `experiments/reset_compat/run.py`, requires its exact SHA-256, and preserves the
production sources and saved images. Existing pin assertions and timeouts remain
unchanged in the full-suite replays. Two faulty wrapper copies must fail the
specific asynchronous-reset and open-drain checks.

```sh
.venv/bin/python experiments/reset_fpga_qualification/run.py \
  --output build/reset-fpga-qualification-01 --build-image
```

Use a fresh directory for every attempt. The optional image build uses the
installed, exact-tree-pinned macOS ARM64 OSS CAD Suite; it neither downloads nor
programs hardware. It applies the unchanged pin map, LPF, build report checker
and ten checker acceptance tests to the isolated candidate. Its image is named
`candidate-eeprom-ulx3s.bit` and does not replace the production image.

The ULX3S wrapper releases its reset at edge three. The candidate's additional
two-edge qualifier completes at edge five. `ready` is a wrapper output used by
the bench and is unconnected in the board top; it is not an external host pin.
The first external probe transition occurs at edge thirteen, after both reset
stages have completed. The existing host holds reset for 10 microseconds, waits
5 microseconds after release and supplies 1 microsecond of command/data setup.
At an established 20 MHz clock, those waits comfortably exceed five edges.

An appended bench retains the original full suite and checks every public pad,
status, ACK, readiness and probe boundary during a stopped-clock reset recovery.
A second appended case replays the source-defined Pico delays with an ideal
clock and first CLEAR command. These are public-pin simulations and source
review, not execution of Pico firmware, analog PLL simulation, external GPIO
timing measurement or proof that a real PLL has locked before the host starts.
Readiness is not redefined to claim the candidate's core is ready at edge three.

The appended stopped-clock case is longer than the historical bench's 1 ms
global watchdog; its isolated copy must explicitly extend that global watchdog
to cover the 2 ms pulse. That change permits the new workload and does not relax
any individual loader, status, reset or pin-check deadline.

All commands, exact input snapshots, hashes, first-failure logs and optional
FPGA artifacts stay in the new directory. ECP5 routing does not establish
CMOS5L ASIC timing, reset recovery/removal, minimum reset pulse width or silicon
behavior. No candidate is promoted by this experiment.
