# JTAG controller firmware on Buscraft

This experiment uses one unchanged engine to drive a JTAG TAP while the peer
engine transmits UART. It is a fourth demonstrated protocol family, with a
specific controller role: read a device identifier and check the serial path
through a one-bit BYPASS register. The fixture is an original behavioral model,
not a commercial device or an instruction-set simulator.

The measured firmware occupies **34 of 128 words**, leaving 94 words in its
engine. All six positive cases passed. Each observed exactly 74 TCK rising
edges: reset/navigation plus a 32-bit ID scan, four-bit IR scan and 16-bit
BYPASS scan. Each run decoded ten complete UART frames, including four wholly
inside the JTAG session. All three deliberately incorrect controls failed.

The resident program exposes three entry points: clock a TMS sequence, shift a
data chunk, and shift the final bit while leaving the shift state. A host writes
TX, count and PC through the normal paused-engine loader controls, then resumes.
There is no host operation between the bits of a chunk. Each chunk ends with TCK
low, and received bits are read through the public snapshot commands. Longer
scans require host-managed chunks; the demonstrated ID scan is 32 bits, the IR
is four bits, and the BYPASS test shifts 16 bits. The firmware does not discover
chains, execute SVF, program a device or implement a processor debugger.

Logical pins P0..P3 are TCK, TMS, TDI and TDO. The first three are outputs;
TDO has an input-only route. The tests place JTAG on either engine's four-pad
bank, with UART on the other bank. Three synthetic IDs and three BYPASS payloads
exercise both placements. These ID values are test patterns, not claims that a
particular manufacturer's silicon has been tested.

The generated entry points are `tms=5`, `data=14` and `last=24`. While paused,
stage a TX byte and execute loader command 6, stage a count (1..8) and execute
command 8, stage the entry PC and execute command 7, then execute RESUME (5).
After the next pause, snapshot RX (3), select the RX readback, read its low
nibble, select its high nibble (4), and read that nibble. `last` always performs
one bit; its count argument is unused. A short right-shifted result occupies
RX's high bits; eight shifts replace the whole byte. The tested final byte
uses seven `data` bits followed by one `last` bit.

The TAP updates its serial output on falling TCK and takes TMS/TDI on rising
TCK. Firmware samples the synchronized TDO during the following stable high
phase. The fixture checks pin transitions, exact scan lengths and LSB-first
readback. It also checks that UART frames overlap JTAG work, decode correctly,
and retain their programmed 64-core-clock bit period. Separate wrong-TDO,
wrong-TAP-path and wrong-sample-pin controls must fail this same audit.

Run with Python 3 and local Icarus Verilog tools; no network access is needed:

```sh
python3 -B experiments/jtag_flex/run.py \
  --iverilog /path/to/iverilog --vvp /path/to/vvp \
  --output build/jtag-flex-fresh
```

The output must be new. The runner saves all source files, firmware, tool
identities, commands, compiler/simulator logs, pin traces, readback and audits.
Repeat the retained implementation directly:

```sh
python3 -B build/jtag-flex-fresh/source/experiments/jtag_flex/run.py \
  --iverilog /path/to/iverilog --vvp /path/to/vvp \
  --output build/jtag-flex-repeat
```

The compact submission archive can be restored and independently re-audited:

```sh
python3 -B experiments/jtag_flex/check_evidence.py --output build/jtag-flex-restore
```

That command reruns the pin/readback auditor on the retained traces; it does not
rerun RTL. The archive retains source, firmware, commands, logs and observations
from both measured executions. Compiled `.vvp` binaries are omitted and their
identities recorded; Icarus can rebuild them from the retained source.

The checked plan is in [plan.json](plan.json). Its digest is frozen before the
first RTL run. Failed runs are retained alongside successful runs. Every run
checks the three production RTL hashes against the frozen engineering baseline. The experiment adds no
dedicated JTAG logic and does not change the production chip.

This is digital RTL simulation at a modeled 20 MHz core clock. The selected
instruction spacing, input synchronization and public-loader work limit the
demonstrated transfer rate; it is not a physical maximum-frequency result.
Within a data chunk, observed TCK periods are 700 ns (14 core clocks, about
1.43 MHz). The shortest high phase is 200 ns for navigation and 250 ns for
data; the shortest low phase is 450 ns. Host pauses make whole-session
throughput lower than this in-chunk clock rate.
The target has no propagation delay, electrical model or SDF annotation. This
does not establish IEEE 1149.1 conformance, arbitrary chain support or physical
board compatibility. The interactive fixture disables the watchdog and uses
STOP to release the JTAG outputs.
The target starts in Test-Logic-Reset; the trace verifies the five high-TMS
reset clocks, but this suite does not test reset from every initial TAP state.

Protocol references (behavioral code was written for this experiment):

- [Altera JTAG pin descriptions](https://docs.altera.com/r/docs/820038/current/jtag-boundary-scan-testing-user-guide-agilex-5-fpgas-and-socs/jtag-pins?contentId=cxdUxXdxTjV_mjJ0EGlvPA)
  specify TDI/TMS sampling on rising TCK and TDO changes on falling TCK.
- [Arm ARM946E-S Technical Reference Manual, section 9.3](https://documentation-service.arm.com/static/5e8e3ee588295d1e18d3aa82?token=)
  supplies a TAP transition diagram and the four-bit IDCODE/BYPASS instruction
  semantics used by this deliberately small fixture: a 32-bit ID register and
  a zero-capturing one-bit bypass path. This is not an ARM946E-S model.
