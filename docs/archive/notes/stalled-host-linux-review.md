# A Linux application recovers after approvals stop

**The application receives an I/O error, then successfully retries after the
target is rearmed. UART continues throughout.** Two measured QEMU Linux boots
connect actual `I2C_RDWR` calls through the kernel I2C core and our virtual
adapter to the unchanged Buscraft RTL. The demonstration follows recovery from
public bus pins through the kernel to the application. It is a generic I2C
application, not an MCP23017 driver recovery test.

## What happened

The application writes two bytes to address `0x20`: the observed wire sequence
is `40 00 5a`. The 50-word target program holds SCL before each ACK while a
separate approval-client process supplies decisions. Its single 16 ms budget
starts at the first hold and continues across successful progress. An
independent controller and the chip clock remain active when the approval
client closes its socket after its second decision.

| Measured case | Initial application result | Final held ACK released after | Result after rearm |
|---|---|---:|---|
| Healthy, all three approvals | One message transferred; errno 0 | 15.001050 ms | One message transferred; errno 0 |
| Approval client closes after two decisions | `I2C_RDWR` returns −1; `EIO` / errno 5 | 16.000050 ms | One message transferred; errno 0 |

Times are relative to the first actual SCL hold. The independent observer
decodes every byte, ACK/NACK and STOP from public pins, then links the bus
outcome to the adapter response and actual guest result. It verifies a stale
RESUME at +34 ms cannot revive the operation, and an engine-1 STOP/START at
+36 ms permits the retry. There is no global reset or peer-engine restart.

The 11-word UART program is unchanged. Each active capture contains at least
**779 complete UART frames**, and its complete output/enable timing matches an
isolated reference from 100 µs through 50 ms. Startup is observed too: each
active/reference execution has 514 acknowledged host exchanges and 16 route
readbacks, verifying the loaded 11/50-word programs and pin map.

These are **two measured Linux boots and two isolated RTL references**,
separate from the engineering runs.
The independent observer rejects **22 corrupted-evidence controls**; these are
checks on copied observations, not additional Linux boots.

## A failure in our fixture

The initial healthy run worked, but the failed transaction exposed a bug in
our old virtual adapter: its signed negative status was compared with an
unsigned message count. It rejected `-EIO` as an oversized positive result,
so the error could not reach the waiting application.

We preserved that run and the old adapter. A new source copy changes one
comparison to check the upper count bound only for nonnegative statuses.
The rebuilt module is bound to the exact kernel Image used for the experiment.
Each measured boot also attempts an oversized positive response and verifies
that the adapter still rejects it with `EPROTO` before accepting the actual
wire-derived response. This is a repair to our test infrastructure, not an
upstream Linux bug or a chip modification.

The [engineering history](../../../results/stalled_host_linux_history.json) retains
the failure, successful engineering run and both module-build receipts. The
first rebuilt module was not used because its receipt identified a different
kernel Image; the second was bound to the selected Image. The module bytes
happen to match. That does not remove the need for an exact dependency record.

## Reproduce and assess the result

- [Plan, source and execution commands](../../../experiments/stalled_host_linux/README.md).
- [Measured results](../../../results/stalled_host_linux.json),
  [archive index](../../../results/stalled_host_linux_evidence_index.json) and
  [restoration receipt](../../../results/stalled_host_linux_verification.json).
- Source and observations packet (`results/stalled_host_linux_evidence.tar.gz`, not included)
  and retained engineering attempts (`results/stalled_host_linux_history.tar.gz`, not included).

Execution source is `e31d99e357cd1edda4d105aff13cb05ea14cb524`; its freeze
record binds all 28 retained source files, the plan, module, kernel and cached
runtime. The source/observation export omits compiled boot products and
generated simulator files with explicit identity records. The full local run
retains those bytes. Restoration repeats the observer and its corrupted-copy
controls; it does not boot Linux, rerun RTL or verify omitted executables.

The digital controller derives failure from the sampled NACK. Its choice to
map that failure to `EIO` is fixture behavior; physical Linux controllers may
return a different error or impose a shorter stretch timeout. The target
receives but does not independently validate the three bytes and implements
no storage or MCP registers. The 16 ms policy belongs to this instrument.

Explicit bus, control and idle operations advance simulated time. Waiting for
QEMU or local IPC does not. Recovery therefore requires continuing chip power
and clock and a live independent bus controller; this is not calibrated Linux
wall-clock timing or a full-machine failure test. There are no SDF delays,
board measurements or silicon results. The Buscraft RTL and baseline archive
are unchanged.

## Fresh dependency rehearsal

The [single-command reproduction guide](stalled-host-clean-reproduction.md)
now records a second execution from clean source `896934c`. The documented
historical dependency build rebuilt the runtimes, kernel and modules, passing
all 25 Linux qualification phases. The new command then rebuilt the repaired
fixture and guest and repeated two Linux boots and two isolated UART references.
Both cases reproduced the original outcomes, with 779 complete UART frames
per case and all 22 observer controls rejected.

The new result (`results/stalled_host_linux_clean.json`, not included),
[setup packet](../../../results/stalled_host_linux_clean_setup.json) and
[observation packet](../../../results/stalled_host_linux_clean_evidence_index.json)
retain their own identities. Both checkouts stayed clean; the original
experiment code, plan and baseline archive were unchanged. This is additional
reproducibility evidence, with the same digital-model limits.
