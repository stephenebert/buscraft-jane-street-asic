# Stalled control host, fixed operation budget, continuing UART

This plan is written before execution. Preserve flex-v3 release
`39baefd6d366a2acd9d109141b951e8599530738`, all existing RTL and evidence.
Keep the repository private. Add experiment firmware and fixtures only.

## Practical question and scope

Can an interrupted interactive peripheral test release its bus on a fixed
operation deadline, then accept an explicitly rearmed retry while its other
engine continues UART? This is a small RTL mechanism test, not a new Linux
integration, user study, hardware measurement, or proof of general superiority.

The generated controller writes `a0 00 5a` using 100 kHz I2C. The target holds
SCL before each ACK with SDA released, waiting for host approval. Expiry
releases the bus and must produce an actual wire NACK, followed by STOP.
Explicit selected-engine rearm must permit the same three-byte write to ACK
and finish. These are bounded framing programs, not complete EEPROM models.

Linux's [fault-injection documentation](https://www.kernel.org/doc/html/latest/i2c/gpio-fault-injection.html)
explains why a device holding the bus can prevent communication/recovery.
The 16 ms budget here is **our debugger operation policy**, not an I2C timing
requirement or a claim of SMBus conformance.

## Contract frozen for the first gate

- Arm a single deadline at the first target SCL hold; never renew on progress.
- Expiry must release target SCL/SDA between 16.0 and 16.1 ms after that hold.
  The allowance admits a timer serviced once per 64 us UART frame. Report
  actual precision separately. All valid final decisions occur by 15 ms.
- Preserve continuous repeated `55` UART, 8-N-1, 6.4 us/bit, on UIO3.
  Compare every UART transition and enable against that implementation's
  isolated reference, including rearm; independently decode the bytes.
- SDA6/SCL4 are resolved open-drain wires with ideal pull-ups. The controller
  respects clock stretching. The chip clock never stops when the host does.
- Late approvals cannot revive an expired transaction. A stale command window
  is followed by explicit selected-engine rearm and a successful retry.
- The trace lasts 50 ms. Initial START is at 105 us after setup begins at 100 us; retry is scheduled at
  36 ms after first hold. No global reset or peer restart is allowed.

Approval offsets from first hold (microseconds):

| Case | First | Second | Third | Expected initial result |
|---|---:|---:|---:|---|
| Fast | 100 | 300 | 500 | Three ACKs |
| Early long | 12000 | 13000 | 14000 | Three ACKs |
| Late short | 1000 | 14000 | 15000 | Three ACKs |
| Never | disconnected | disconnected | disconnected | NACK first byte at deadline |
| After progress | 1000 | disconnected | disconnected | NACK second byte at deadline |
| Late disconnect | 1000 | 14500 | disconnected | NACK third byte at deadline |
| Partial late | 1000 | 14500 | partial at 15000 | NACK third byte at deadline |
| Late reply | 1000 | 14500 | 17000 | NACK before late reply |

## Capable comparison, not a forced failure

Pinned Tempo revision `65e0a742c1f91ac730c137afea5e154287267d67` remains
unchanged. Give it independent dividers, native timeouts, FIFO transport,
shared events, and optimized firmware. Test a per-wait reference and a capable
overall-deadline implementation. Repeated55 is deliberately simple for both
UART engines; no claim relies on filling Tempo's program memory.

One allowed implementation feeds public UO5 back to spare UIO0. UO5 reports
TX FIFO **space**, so a four-byte approval fills the FIFO before the core
consumes it. Polling for full plus a deadline event avoids blocking in PULL
when the host disconnects partway through a packet. Keep the public host
address selecting engine1 for this signal. Report the wire, pin, packet bytes,
and program use. Other simpler faithful implementations are allowed; an
unimplemented port is not an architectural impossibility.

A capable Tempo match with equivalent support disproves the proposed
advantage. A match requiring extra support permits only a narrow integration
cost claim. A port failure alone does not establish incapability. Retain
engineering failures and amendments, then freeze any repaired candidate before
rerunning the full matrix. Audit public wire data and corrupt copied evidence
to test the observer. No SDF delays or physical measurements are included.
