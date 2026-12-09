# Public-pin reset and enable experiment

This bounded digital experiment tests the actual
`tt_um_stephen_ebert_protocol` top, using public loader pins, status, output
data, output enables and resolved ideal pull-up pads. It does not instantiate
the FPGA wrapper, read internal registers, force nodes or write program memory
through hierarchy. Every instruction enters through the real request/ACK
loader. Existing production sources and prior results remain unchanged.

Run it locally into a **fresh** directory:

```sh
.venv/bin/python test/prehardware_reset/run.py \
  --output build/prehardware-reset-frozen-01
```

The default runtime is the existing local OSS CAD Suite. The gate input is the
stored official run `35976958169` final netlist, SHA-256
`b9cdad824e2026a3916c9d1f4341c7d049ea027857007eaf964ce50f7e117b06`.
The runner requires that exact netlist, the unchanged production RTL hashes,
and the previously recorded IHP simulation-library hashes. Explicit `--suite`,
`--netlist` and `--pdk-root` paths are supported without relaxing those checks.
It performs no network access, synthesis, routing, USB access or programming.

## Tested operating sequence

REQ, command and data are driven to zero at reset/disable assertion. The normal
sequence samples asserted reset on four rising clock edges, parks the clock
LOW, releases reset away from an active edge, observes a 75 ns guard, resumes
four clocks with the host pins held zero, and only then issues loader requests.
Enable-only recovery uses four disabled edges and four settled edges too.
The board helper may use a longer hold/guard; this test does not set an analog
minimum. Its manual clock has explicit high/low delays and a 1 ns observation
settle step, rather than pretending to be a measured oscillator.

Program A is `SET 0; DIR 1; JMP 2`: P0 stays low while running. Program B is
`SET 0; DIR 6; PAUSE; HALT`: P1/P2 stay low while paused, then release on RESUME.
Their distinct externally observed directions and status prove that reload and
restart execute the requested program. Loading itself must leave the protocol
pins undriven until START. Each request requires a changed ACK after the real
synchronizer/acknowledgement latency; static or immediate ACK does not pass.

Each positive replay has 21 named scenarios:

- Initial sampled-reset startup, followed by START with invalid memory.
- Twelve resets: both running and paused programs, assertion during clock LOW
  or HIGH, at offsets 3, 11 and 19 ns away from the selected reference edge.
  Release stays on a parked LOW clock with varying offsets. Each case checks
  immediate masking without another clock, peer-held pad resolution, durable
  idle state, old-program invalidation, and loading the other program.
- Two enable-only recoveries which retain program validity and restart it
  without rewriting or clearing instruction memory.
- Four deliberately unsampled 2 ms pulses: reset and enable for each program.
  These are expected to restore the old driven state when the mask is removed.
  They then recover through sampled reset and prove program invalidation.
- Two separately ordered parked-clock releases: reset before enable and enable
  before reset. Partial release must remain masked.

## Controls and evidence

The same bench runs on behavioral RTL and the stored official mapped netlist.
Both must pass the safe sequence and reject two named negative controls:

- Omit the sampled reset edges only after a known active pin hold. Release must
  fail `SAMPLED_RESET_REQUIRED`; the test does not rely on unknown power-up state.
- Replay the reviewed Tiny Tapeout demo's default ordering from that active
  state: clock stopped, reset low for 2 ms, reset released, clocks resumed.
  It must fail `TT_DEFAULT_NO_SAMPLED_RESET`, because no clock edge sampled reset
  low. This is the reset ordering under review, not execution of board firmware.

Two isolated RTL copies remove respectively the reset and enable terms from the
top-level OE mask. They must fail `RESET_MASK_WITHOUT_CLOCK` and
`ENABLE_MASK_WITHOUT_CLOCK` respectively. The real RTL files are never edited.
Together these make eight runs: two positive replays and six expected rejections.
An unrelated compile failure, timeout or different failure cannot satisfy a
negative control. All run logs and public-signal VCDs remain in the output.

`report.json` binds the source files, tool executables, netlist, cell models,
commands, exact mutations, logs, simulation binaries and waveforms. The runner
checks source hashes again after execution. It refuses an existing output
directory. The first exploratory directory retains a bench declaration-order
compile error; the next run passed after correcting that declaration only.

## Limits

The gate replay has **zero delay and no SDF**. Icarus reports unsupported
edge-sensitive `ifnone` specify paths from the unchanged cell library; those
timing diagnostics remain in the compile log. This experiment uses the
functional cells and makes no timing-check claim.

Immediate masking is observed after a digital settle interval; it does not
measure pad release delay, glitches, metastability or asynchronous recovery/
removal. The finite phase choices do not cover continuous phase space. Neither
unknown analog power-up state nor a future shuttle's reset circuit is modeled.
The separate FPGA wrapper has its own reset-release logic and is outside this
bench. Passing establishes these digital obligations under the declared
external sequence, not general physical startup safety.
