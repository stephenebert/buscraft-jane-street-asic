# Read-clear integration experiment

September 23, 2026. This is a bounded intermediate integration test, not a
replacement for the complete [sensor contract](tmp117-pin-contract.md).
The program and result are to be evaluated after this contract is recorded.

## Question and ordinary comparator

Can one unchanged 64-word core image serve repeated I2C pointer/read pairs,
retain a ready event, return that event exactly once, and clear ALERT without
host intervention? The comparator is the existing ordinary pin target,
initialized with one already-completed conversion. A new hardware timer is
not justified by success or failure of this test.

The fixture begins in shutdown with temperature `0x0c04`, configuration
`0x2404`, and active-low ALERT asserted. Temperature `0x0c04` is deliberately
chosen to share its low byte with configuration. Any code-size saving that
depends on this choice must be reported; arbitrary temperature values are
not part of the fit claim. The ordinary target reaches this state by a
one-clock conversion before the first controller transaction.

Both temperature and configuration reads consume ready. The first status
read returns `0x2404`; subsequent status reads return `0x0404`. Temperature
always returns `0x0c04`. The returned word must retain its snapshot while
ready clears. A controller that uses its first status sample can finish;
one that discards the sample and waits for ready on later reads must time out
within the declared polling budget. This is a constructed controller error,
not a claim about third-party firmware.

## Wire and execution scope

- Address `0x48`, pointers 0 and 1, 16-bit words, MSB first, controller ACK
  after the first byte and NACK after the second.
- Every read selects its pointer again. Test both repeated START and STOP
  between pointer selection and read addressing. Direct reads retaining a
  pointer across earlier completed reads are outside this experiment.
- A first-byte NACK is a legal short-read abort. It consumes ready and must
  release the bus so a later pointer/read pair can work.
- Unsupported addresses/pointers and an ACK requesting an unsupported third
  byte must release/fault as documented by the program. Recovery after such
  a fault may require the ordinary public restart.
- Nominal controller high and low phases are each 100 core clocks at 20 MHz.
  Include a 311,000-clock low phase during traffic. This tests retained state,
  not an autonomous conversion deadline.
- Pins 0/1 are SDA/SCL, pin 2 is ALERT. No extra state pin is permitted. The
  only driven levels are open-drain zero; SCL and pin 3 remain undriven.
- The existing pin comparator consumes ready at physical read-address ACK
  rise plus two synchronizer clocks. The instruction engine may release ALERT
  later: require release no earlier than that event and no later than eight
  clocks after the physical edge. Report its observed latency explicitly;
  do not claim cycle-identical behavior with the full comparator.
- No host actions after the initial public start, no instruction-memory
  rewriting, no new opcode, private RTL access, or enlarged interpreter.

## Pass and rejection criteria

The executable must fit 64 words and pass sampled ACK/data comparisons against
the independently resolved ordinary pin target across repeated service,
both pointer orders, early NACK, and the low-phase stall. ALERT must obey the
bound above and stay released after consumption. A public-loader RTL replay
must confirm representative state transitions without importing the ISA
interpreter as its oracle.

Reject this construction if it exceeds capacity, uses undeclared state,
requires host assistance, loses the ready snapshot, violates pin ownership,
or fails the corrected/constructed-faulty controller distinction. Passing
establishes only pre-armed read-clear emulation. Trigger writes, autonomous
conversion, variable old/new results, and full TMP117 behavior remain open.
Code compression and this familiar register side effect do not establish
originality or predict competition selection.
