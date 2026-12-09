# Engineering direction: serial acquisition origin result

September 23, 2026. **The diagnostic works, but these examples do not justify
adding origin-tag hardware.** The user has no external engineer to supply the missing
direction. We own the engineering: define a mechanism, construct an independent
comparison, run the smallest useful test, and revise the decision from evidence.
The receiver-population work remains preserved; this investigation does not
reopen it or make it the default submission contribution.

Three fresh proposals were considered. Known ingredients do not automatically
disqualify a useful specialization, but a new name or a weak comparator does
not establish one. The selected experiment is specified in the preceding
[serial-origin plan](archive/plans/serial-origin-experiment-plan.md).

## 1. Instruction-selected output patch overlay

The proposal matches a downloaded program counter and occurrence count, then
applies a mask to the retiring instruction's output value or output enable.
It would inject a controlled peripheral response fault without inserting extra
instructions into the protocol program.

[FIJI, sections 3.1–3.4](https://link.springer.com/article/10.1186/s13639-019-0088-7)
already provides runtime-configurable signal manipulation, internal/external
triggers, pass-through behavior and cycle-accurate fault timing. Separately,
[AMD's TMR fault injector](https://docs.amd.com/r/en-US/pg268-tmr/Fault-Injection)
replaces an instruction at a selected program-counter address. Neither source
is being credited with our exact serial output-mask circuit. They establish
the principal control and injection mechanisms.

Our engineering reduction is more direct: give a conventional monitor the same
retirement pulse, PC, output value and enable. A match counter and output mask
then implement the proposed behavior. No residual operation or measured
advantage distinguishes the overlay from that comparator. Also, the claim
that ordinary instrumentation necessarily adds instruction cycles would be
wrong: [RP2040 PIO side-set, section 3.5.1](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf)
can update configured pins alongside an instruction.

**Decision:** retain fault injection as ordinary infrastructure if needed; do
not build this overlay as the originality lead on the current argument.

## 2. Selectable torn-write images

The proposal keeps a before-image `B`, pending image `W`, write mask `m`,
programmable per-byte rank `r`, and progress `k`:

```text
read(a) = W[a] if m[a] and r[a] < k, otherwise B[a]
```

A timer advances progress and drives busy status. A simulated power-loss event
freezes progress while resetting the emulated parser. Keeping the images
immutable permits selecting another cut without first rewriting the page.
This models one pending operation; another operation requires completion or
materialization. It is a declared digital fault model, not a model of physical
EEPROM damage. No actual power interruption is required.

The strongest inspected overlaps are concrete:

- [Zephyr's flash simulator](https://github.com/zephyrproject-rtos/zephyr/blob/main/drivers/flash/flash_simulator.c)
  already supports partial writes through `max_len`, operation-count thresholds
  and per-byte callbacks.
- [littlefs's emulated block device](https://github.com/littlefs-project/littlefs/blob/master/bd/lfs_emubd.c)
  supplies power-loss hooks, out-of-order write restoration and copy-on-write
  state copying. Failure campaigns and inexpensive restoration are established.
- [NORM, sections 4.1.1–4.1.3](https://arxiv.org/pdf/2202.07948) implements
  programmable memory-access delay, busy signaling and simulated power reset.
  It deliberately completes accepted writes atomically, so it is not the same
  torn-page projection.

The exact rank projection was not established by these inspected sources. That
does not demonstrate its originality or value. A competent staged-buffer plus
committed-memory engine already performs only one byte write per programming
tick. The projection does not save the two data images and adds selection logic.
For a 16-byte example, ordinary restoration may fit entirely inside serial
command overhead. A provisional estimate of roughly 400 storage bits excludes
the loader, selection logic and protocol core; it is not an area result.

The useful own-device demonstration would compare naive overwrite with a
two-record update at every byte-progress cut. Its decisive comparator would
perform the same public reads, busy timing and restart behavior using ordinary
sequential commits. If restoration is hidden and the comparator costs no more,
the projection supplies no demonstrated architectural benefit.

**Decision:** preserve the proposal, but do not run a second implementation
project alongside the selected experiment.

## 3. Serial acquisition origins: selected for the small gate

Label each acquired bit with its input pin, synchronized frame ordinal and
most recent synchronized rising-clock ordinal. Propagate that identity through
the downloaded program's shift, copy, reverse and inverted-output operations.
A paused query can identify the origin of a live bit even when an erroneous
program returns the expected numeric value. Counting acquisition instructions
instead of observed clock edges would conceal duplicated sampling.

This belongs to established information-flow and provenance work:

| Primary source | Established overlap |
| --- | --- |
| [Suh et al., dynamic information-flow tracking, sections 3–4](https://csg.csail.mit.edu/pubs/memos/Memo-467/memo-467.pdf) | Input tagging and instruction-driven metadata propagation in hardware. |
| [DataTracker, implementation discussion](https://research.vu.nl/ws/portalfiles/portal/1040158/dtracker-ipaw14.pdf) | Rich source identities, including resource and input offset, propagated through unmodified program execution. |
| [Ma et al., Dependency Monitor and LossCheck, sections 4.3–4.5](https://homes.cs.washington.edu/~baris/public/fpga-bugs.pdf) | RTL dependency tracking and bounded shadow metadata for locating data loss without retaining an entire propagation history. |
| [PoDIFT, Computers & Security, 2024](https://www.sciencedirect.com/science/article/pii/S0167404824003778) | An explicit SPI application of taint/source/path tracking; applying DIFT to SPI alone is not our contribution. |

These sources do not, by themselves, establish every detail of the proposed
serial acquisition interface. The residual hypothesis is the practical value
of a bounded live-bit origin map aligned with the actual synchronized inputs
consumed by a downloaded serial program. We claim neither new DIFT nor proven
originality of this specialization.

The fixed demonstration uses equal-cycle faulty/control programs: duplicate
one acquisition and omit another on zero data; reuse the previous frame's TX
byte when both frames contain zero; and omit reversal for palindrome `A5`.
Returned values and output enables must match while origins differ as expected.
Intentional duplication, old-frame replies and alternate bit order must also
be accepted under their corresponding contracts. Origins alone do not define
correct behavior.

The fair general comparator records only provenance-relevant semantic events
and reconstructs the same query off chip. It need not log WAIT cycles or
unchanged pins. Simpler expected-edge, TX-generation and copy-order monitors
can diagnose the three declared mistakes with less state; we do not describe
them as incapable merely because they omit arbitrary origin queries.

The plan budgets 24 live labels at 21 bits each: **504 payload bits**, excluding
shared detector counters, validity, capture/readout and control. Compare a lean
event encoding at the identical first-response query and at completion. Payload
counts do not establish mapped area, power or timing. If the event trace answers
the same questions within this payload budget, these examples do not justify
adding tag hardware. Keep any useful checker and stop before RTL integration.

Labels describe direct data lineage only. They do not prove analog capture
correctness or follow branch/control dependence. Constants, inversion,
output-enable lineage, session reset and counter exhaustion require explicit
handling. Overflow must invalidate the diagnostic instead of reusing an old
identity. Host register writes are outside this gate and cannot silently become
tracked inputs.

## Measured result and decision

The [executable gate](../experiments/serial_origin_gate.py) passed all three
faulty/corrected pairs. All six programs returned the expected byte, held MISO
enabled at all eight reply samples, respected pin ownership, released MISO and
paused without a fault. The origin contract distinguished the exact mistakes:

| Case | Both returned | Correct source sequence | Faulty source sequence |
| --- | --- | --- | --- |
| Duplicate/omit sample | `00` | Frame 1, edges `1 2 3 4 5 6 7 8` | Frame 1, edges `1 2 3 3 5 6 7 8` |
| Stale TX copy | `00` | Frame 2, edges `1 2 3 4 5 6 7 8` | Frame 1, edges `1 2 3 4 5 6 7 8` |
| Missing reverse | `A5` | Frame 1, edges `1 2 3 4 5 6 7 8` | Frame 1, edges `8 7 6 5 4 3 2 1` |

The same faulty origin sequences pass when declared intentional. The ordinary
expected-edge, generation and copy-order predicates also diagnose their
respective faults. An additional asymmetric-payload control sends `96`: missing
reverse returns `69`, so ordinary byte checking catches it. The value-silent
examples demonstrate a diagnostic capability, not a failure of comprehensive
data-pattern testing or a reason to prefer this method for every workload.

The decisive comparator used less payload storage at both specified queries:

| Case | Trace bits at first reply sample, corrected/faulty | Trace bits at completion, corrected/faulty | Live tag payload |
| --- | --- | --- | --- |
| Duplicate/omit sample | 208 / 208 | 264 / 264 | 504 |
| Stale TX copy | 388 / 384 | 444 / 440 | 504 |
| Missing reverse | 208 / 208 | 264 / 264 | 504 |

The independent event interpreter reconstructs all four live-origin vectors
after every modeled step. Across the six main runs, 3,206 step comparisons
also confirm that the observer leaves ordinary interpreter state unchanged.
There are 33 application checks and 37 semantic controls, including old
synchronized-input alignment, coincident frame/clock edges, right shifts,
constants, inversion, output enables, release, session reset, frame and edge
counter exhaustion, and rejection of detected out-of-band state changes.
The report contains executable words, immutable first-query trace prefixes,
origin vectors, decisions and source hashes.

A [separately written semantic audit](../experiments/serial_origin_audit.py)
checks the saved query prefixes and six additional asymmetric executions.
It derives consumed inputs from resolved pin history two clocks earlier,
checks 64 acquisition identities, and reconstructs register/output values
from the labels in 12,824 comparisons. All pass; the
[audit report](../results/serial_origin_audit.json) records its inputs and hashes.
This is additional semantic validation, not a change to the fixed storage test.

This is model evidence. Replay has separately written update logic but shares
the event producer and existing numeric interpreter; it is not independent RTL
or physical evidence. Payload costs exclude the items declared in the plan,
and neither implementation was synthesized. The labels name a pin and its
observed frame/edge epoch, not a unique analog sample instant. They cannot
distinguish changing data sampled twice within one such epoch. The fixed receive
waveforms keep data stable over the relevant high phase.

**Decision:** reject the storage justification for adding tags to the chip on
these demonstrations. Preserve the software checker as an experimental debug
aid; leave the core RTL and compiler unchanged. The exact serial-origin
specialization remains a possible applied contribution, but neither its
originality nor its value over competent alternatives is established. A longer
undrained trace could change the storage comparison; without a concrete need,
that is speculation and does not justify another implementation project.

Reproduce from the repository root:

```sh
python3 experiments/serial_origin_gate.py
python3 experiments/serial_origin_audit.py
```

Full evidence: [serial origin report](../results/serial_origin_gate.json).
The result narrows our engineering options; it does not predict competition
selection or shift the engineering work to an outside person.
