# What can a reload change?

Choose any one of the four engines, K. Compare two copies of the chip at
the same rising edges. One host can stop K, clear it, load a different
program, read it back and start it. The other host can leave K alone.

**Under the conditions below, the other three engines take the same
steps, clock for clock.** All 723 core and loader bits per peer agree,
including the input synchronizers and the program-valid bits. OUT and
OE agree on every pad K does not own. The host status port, K's pads
and K's downtime are outside this claim.

## Conditions

* Start from a common active state after reset release, with matching
  memories and read responses. A pending peer load must belong to a
  running peer. A common prefix of execution provides this starting
  point. Keep the clock, reset release and enable common and active.
* Each host may be idle, select a bank or address K. Exclude the route
  commit command (0x14). This restriction applies at the **accepted**
  request, using the captured bundle and bank. The two hosts need not
  send the same commands or use the same timing.
* Every pad sampled by a peer must give the same digital input on both
  sides. Count input-only aliases too. The [experiment](../pilot.sv)
  routes E1 to pad 4, E2 to 2, 3, 5 and 6, and E3 to 7. E0 owns 0 and 1.
  None of the other three even samples 0 or 1.
* Pick a set of shared words containing every address a peer reads. K
  must never store to those words in either execution. Peers may share
  them freely. In this experiment the set is {257, 511} and E0 uses
  0–11. The [runner](../run.py) checks the literal addresses in every
  word of all five images, including code that might never execute.
* Assume deterministic synchronous SRAMs. A read returns the addressed
  word at the next edge. A full write changes only the addressed word.
  There is no assumption that the shared read bus always agrees.

## Why one edge is enough

[run.py](run.py) flattens the qualified RTL in Yosys and exposes all
3,044 register bits and five SRAM interfaces in each copy. It checks
the register clocks, widths, asynchronous clear types and macro ties.
[pair.sv](pair.sv) connects the current peer states and instructions,
ownership maps and shared scheduler state in common. The host state,
K's core, loader and instruction, pin inputs and shared return buses
can differ. For each K, a SAT query asks for any violation.

1. **Pad feedback.** Even before assuming equal inputs, the current OUT
   and OE agree off K's ownership mask. Equal external drives and the
   same digital pad resolution therefore give equal samples there,
   including on pads the peers drive themselves. The step preserves
   the masks and active routes. The [ownership proof](../../../test/build7_properties/)
   separately rules out overlapping reservations after reset.
2. **Peer state.** Given the input conditions, all peer successor bits
   agree. Their instruction macros read equal addresses and never
   write. Equal program memories therefore produce the next common
   instructions. The grant vector and next scheduler phase agree.
3. **Shared stores.** The query tracks one arbitrary 9-bit address. Unless
   K issues a store there in either copy, the actual macro writes there
   agree in both enable and value. Apply that result to each protected
   word. Equal contents at the start remain equal, even when peers
   write to one another.
4. **Read in flight.** Only if a peer has a pending load must the current
   shared responses agree. The common prefix supplies the first such
   response. The query proves a peer's next pending bit is exactly an
   accepted read. It also proves the peer remains running for that
   response and both macros read the address in the peer's instruction.
   Since that word is protected, the next responses agree whenever
   needed. In all other cycles the two return values can vary freely.

These are inductive step checks with an explicit starting condition.
They apply for any duration that the conditions hold. They do not prove
boot or loader liveness, the behavior inside an SRAM macro, firmware
correctness, electrical isolation, or the absence of between-edge glitches.

## Reproduce

At the checkout root, the first command checks the saved [receipt](proof.json)
and hashes. The second runs the actual SAT queries with Yosys and keeps
the circuits, scripts, solver logs, witnesses and a fresh receipt in a
new directory. I used Python 3.9.6 and Yosys 0.69+75.

~~~sh
python3 -B experiments/live-reload/formal/run.py
python3 -B experiments/live-reload/formal/run.py --out build/live-reload-proof
~~~

All four violation queries were unsatisfiable. Yosys also found 24
examples and 16 negative controls. For each K, STOP, CLEAR, a program
write, readback, START and a bank change could each coincide with a
peer read while all three peers ran. I then asked for a difference
after relaxing one condition at a time. Stopping a peer, changing a
sampled pin, writing the watched word from K and changing a pending
read response each gave one. These witnesses cover single edges.
I did not check whether their starting states are reachable from reset.
