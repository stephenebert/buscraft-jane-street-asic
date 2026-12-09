# Stalled-host recovery with continuing UART

**Both Buscraft and a capable Tempo implementation pass all eight cases.**
Buscraft supplies the fixed operation deadline with its existing watchdog.
The tested Tempo implementation supplies the same behavior through a timer
integrated with UART, a public-status feedback connection, and four-byte host
approval packets. This is evidence of a simpler tested integration for Buscraft.
It does not establish exclusive recovery capability, minimum possible Tempo
resources, faster debugging, or general superiority.

## What we tested

A generated I2C controller writes `a0 00 5a`. The programmed target holds SCL
before each ACK, leaving SDA released until the control host approves it.
One 16 ms operation budget starts at the first physical SCL hold and continues
through successful progress. The control host may stop sending commands or
leave an approval incomplete; chip power, its clock, and the independent I2C
controller continue running.

On expiry, the controller must see a real NACK and finish STOP. A stale
approval must not revive the transaction. At first hold plus 36 ms, the host
explicitly rearms only the target engine and retries the write. The other
engine continuously emits `55` UART, 8-N-1 at 6.4 us per bit.

The [plan](../plans/stalled-host-plan.md) preceded execution. It includes three valid
delays, including a 12 ms first decision and a 15 ms final decision, plus five
missing, partial or late approval cases. Expiry must occur between 16.0 and
16.1 ms after the first hold; the upper allowance admits a UART-serviced timer.
The budget is our instrument policy, not an I2C requirement. Linux's
[fault-injection documentation](https://www.kernel.org/doc/html/latest/i2c/gpio-fault-injection.html)
provides the practical motivation: a device holding a bus can prevent
communication and recovery until it releases the line.

This is an interactive ACK target for a controlled write shape. It receives
but does not independently validate the address or implement EEPROM storage.
It is a small mechanism test, separate from the existing authentic driver and
complete Linux demonstrations.

## Results

| Implementation | Contract cases passed | UART / target words | Additional support |
|---|---:|---:|---|
| Unchanged Buscraft, new firmware | 8/8 | 11/128 and 50/128, 16-bit words | One RESUME command per approval; no feedback wire |
| Tempo per-wait reference, our firmware port | 4/8 | 5/64 and 31/64, 24-bit words | Four-byte approval packet; native blocking timeout |
| Tempo overall-deadline candidate, our firmware port | 8/8 | 30/64 and 40/64, 24-bit words | Timer within UART, UO5→UIO0 feedback, four-byte packet, engine1 host-page discipline |

Both Tempo programs run on unchanged
[pinned upstream RTL](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator),
with its source identities, assembler and Apache-2.0 license retained. Tempo
uses a 50 MHz simulation clock; Buscraft uses 20 MHz. Each implements the same
physical-time contract and is compared with its own isolated UART reference.
These are our comparison programs, not submissions authored by Tempo's owner.

There were **27 fresh RTL executions**: eight active cases and one isolated
reference per implementation. All 24 active cases preserved the complete UART
output/enable trace against their reference from 100 us through 50 ms,
including failure, stale approval and rearm. Each window independently
contained at least 779 complete UART frames. Every rearmed retry finished
with all three real ACKs and STOP; no global reset or UART restart was used.

Time from first SCL hold to release of the final held ACK, in milliseconds:

| Case | Buscraft | Tempo per-wait | Tempo overall deadline |
|---|---:|---:|---:|
| never | 16.000050 | 16.000660 | 16.002120 |
| after-progress | 16.000050 | 17.088500 (fails) | 16.002040 |
| late-disconnect | 16.000050 | 30.588480 (fails) | 16.002120 |
| partial-late | 16.000050 | 31.000840 (fails) | 16.002120 |
| late-reply | 16.000050 | 17.001920 (fails) | 16.002120 |

The native per-wait reference works as programmed: successful progress and
partial packet delivery restart its blocking timeout. This misses the fixed
operation budget in four cases. In the late-reply case it also accepts a reply
that should have expired. Its successful retry and UART continuity do not
turn those initial failures into passes.

The stronger Tempo candidate avoids blocking on an incomplete packet. UO5
reports **space available**; low therefore establishes a full four-byte FIFO.
The target polls that feedback and a deadline event, then performs four
nonblocking PULLs. Its UART timer remains active across intermediate progress.
Both chips meet the recovery contract; the extra support is a cost of this
particular Tempo implementation, not a proof that every implementation needs it.

## Evidence and reproducibility

- [Machine-readable result](../../../results/stalled_host.json) and
  [evidence identity index](../../../results/stalled_host_evidence_index.json).
- Self-contained measured evidence (`results/stalled_host_evidence.tar.gz`, not included):
  frozen source/firmware/contracts, upstream license, public loader logs, raw
  pins, events, compile/runtime receipts and observer reports.
- [Commands and restoration procedure](../../../experiments/stalled_host/README.md).
- [Retained engineering history](../../../results/stalled_host_history.json),
  including an initial fixture compilation error and the intermediate run.

The original observer independently decodes wire bytes, ACK ownership,
release timing, STOP, stale-command behavior and UART. It rejected 220
corrupted copies across the qualifying cases. A separately hashed retrospective
observer accounts for every public host handshake, checks the +36 ms rearm,
three retry approvals and approval-before-ACK causality. It passed all 24
active captures and rejected 120 additional corrupted copies. **340 controls
were rejected in total; they are observer tests, not extra DUT executions.**

The stimulus, firmware and RTL were frozen at source commit
`22f31ea277fcb83b361ebfd0d85670b1f7985829`. The retrospective observer changed
none of them. The runner confirmed all 61 frozen input identities and all 38
preserved baseline/prior-evidence identities. Buscraft release
`39baefd6d366a2acd9d109141b951e8599530738`, its three RTL files and available
release archive remain unchanged. The dependency image was already present
locally; this experiment does not claim a new clean dependency build.

## Limits and practical conclusion

The useful distinction is that the operation budget in Buscraft needs neither
an additional status connection nor changes to the peer UART program. That
can simplify an automated peripheral test that must recover from a lost control
connection. The comparison does not measure developer preference or establish
that the extra Tempo setup is burdensome in every installation.

These are selected digital RTL cases at the recorded clock phase, with ideal
pull-ups and a continuing bus controller. There are no SDF delays, analog
board effects, physical measurements or new Linux results. Recovery is not
promised if the failed control host also removes power or stops the chip clock.
The programs are bounded test fixtures, not general I2C/EEPROM implementations.
