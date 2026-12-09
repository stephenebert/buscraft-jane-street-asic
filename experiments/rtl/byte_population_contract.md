# Byte-population experiment contract

This experiment is a programmable two-wire byte echo target, not an I2C device.
It retains eight working bits, eight saved bits, a three-bit counter and a
three-bit phase. The saved byte affects the next transmitted byte. Program
memory is 64 writable 16-bit action bundles, with 40 reachable event/phase
addresses. Synthesis may remove unobservable words or bits. No state padding
is permitted.

Shared callback include `byte_callback.vh` declares `step_context(old, pins)`
returning 26 bits and referencing `program_mem[0:63]` and `cfg_xor[7:0]`.
Context packing: saved[25:18], shift[17:10], count[9:7], phase[6:4],
accepted pins[3:2], commanded pull-low[1:0]. Pins are {clock,data}.
Initial context is 26'd12. The callback updates accepted pins even for a no-op.

Event classification: START=3 for data falling with old/new clock high;
STOP=4 for data rising with old/new clock high; otherwise clock rising=1,
clock falling=2, or other=0. Address is {old phase,event[2:0]}.
Instruction fields:

- [2:0] next phase; [5:3] alternative phase; [6] select alternative if old count=0.
- [8:7] working shift: hold, shift in new data, load saved XOR cfg_xor, shift in zero.
- [10:9] saved: hold, capture shifted-in byte only if old count=0, capture old shift, clear.
- [12:11] count: hold, load 7, decrement modulo 8, clear.
- [15:13] drive: hold, release data, pull data low, data=!old shift MSB,
  data=!(old saved XOR cfg_xor) MSB, pull clock low, release clock, release both.

All operations read the old context. Configuration changes only while disabled.

Module interface for `byte_indexed` and `byte_frontier`:
parameters N=8,R=4,TW=16,L=2; optional indexed parameters are allowed.
Inputs clk,rst_n,enable,cfg_we; cfg_addr[5:0],cfg_data[15:0],cfg_xor[7:0];
sample_pins[1:0], debug_theta[TW-1:0]. Outputs drive_low[1:0],raw[1:0],
fault,fault_capacity,fault_time,debug_tick[TW-1:0],debug_region_count[7:0],
debug_valid,debug_context[25:0]. No internal external-intent bus resolution.

Each enabled rising edge performs logical tick t, starting at zero. Expire old
filter maturities first, compute aggregate command, apply L-tick transport,
then ingest sample_pins for new inertial deadlines at t+theta. raw records the
sample ingested. All architectures use synchronous active-low reset. Disable
resets execution, not program memory. At all-ones time, fault before execution;
faults sticky until disable/reset and release output. Frontier capacity faults
must release outputs, never silently discard regions.

Physical-environment model: each engine gets sample_pins[t]=pad[t-D], D>=1,
where pad is resolved outside it from host releases and its own delayed drive.
The bench starts pad/sample pipelines high. This is a digital sample-delay
model, not an analog synchronizer or metastability simulation. The final
mapping wrapper includes one positive-edge input-register stage. With host
and drive values defined after edge t, the wrapper and engine ingestion
together implement D=2 in that discrete convention. Its gate-level bench must
check this closed-loop timing explicitly, rather than assume the direct-kernel
D=1 trace applies unchanged.

Echo firmware phases: 0 idle; 1 receive; 2 await ACK assertion fall;
3 hold ACK until ninth rising edge; 4 await transmit launch fall;
5 transmit; 6 await final data release fall; 7 done.
START at any phase selects 1, loads count=7 and releases both drives, retaining
saved/shift. STOP while receiving (phase1) selects phase4, allowing subsequent
read clocks to return the previous saved byte after an aborted partial write.
Other STOP events select0. Both cases release drives and retain data/count.
Phase1/rise shifts data in, decrements, branches to2 on old count0, and captures
the shifted byte only on that last receive rise.
Phase2/fall pulls data low, selects3. Phase3/rise selects4, still low.
Phase4/fall drives !saved[7] XOR mask, loads shift=saved XOR mask, count7, phase5.
Phase5/rise decrements, shifts left, selects6 on old count0 else5.
Phase5/fall drives !shift[7], stays5. Phase6/fall releases data, selects7.
All other events hold phase/data/count/drive. A new partial frame preserves
the previous completed saved byte until its final receive rise.

An independent oracle must express protocol actions directly rather than call
the RTL callback. Generic program tests can use a separately implemented action
interpreter. Test clean data, XOR variants, cancellation, filtered glitches,
divergence/reconvergence, deliberate capacity/time faults, and enabled reprogram
protection. Check all receiver contexts and resolved pins, not just output bytes.

Instrumentation must be excluded from mapped functional ports. Measure full
register and metadata activity, not callback counts alone. Mapped area and
unrouted timing estimates are not routed timing or measured power.
