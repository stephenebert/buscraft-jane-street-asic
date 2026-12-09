# Modbus RTU diagnostic on the frozen 8×4

This diagnostic asks whether one Buscraft engine can service a small
Modbus RTU workload after one public-loader transaction, and what prevents
it if it falls short. The baseline is the final 40 MHz RTL at `7618e92` and
its exact functional routed netlist from Tiny Tapeout run `45102735164`
(SHA-256 `c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680`).
This is a new workload in the tracked project. It uses the published Modbus
[serial link specification, section 2.5.1](https://www.modbus.org/file/secure/modbusoverserial.pdf)
and [application specification, section 6.3](https://www.modbus.org/file/secure/modbusprotocolspecification.pdf).

Use modeled digital RX and TX pins, 19,200 baud, eight data bits, no parity and
two stop bits. The peer uses 2,083 core cycles per bit at 40 MHz. It sends
contiguous characters, leaving at least four character times between
transactions. A normal response starts after at least 3.5 nominal character
times of silence from the end of the request and within ten character times.
The software oracle calculates CRC-16/MODBUS over the actual frame bytes
and checks both payload and wire order. This is a bounded exercise rather
than an electrical RS-485 test or a full Modbus conformance suite.

1. **UART.** Receive and transmit changing bytes at the declared cadence.
   Exercise a continuous burst of eight bytes and decode the result from
   pins. RX and TX may be tested individually to isolate their timing and
   code cost. A UART framing error is never a protocol success.
2. **CRC-16.** Start with accumulator state `0xFFFF`, consume changing bytes
   and emit the low and high CRC bytes. Test at least the standard
   `123456789` check (`0x4B37`) and several distinct six-byte request bodies
   selected after the image is built. Measure assembled words, live mutable
   state and cycles from one supplied byte to readiness for the next.
   Isolated stages may use a simple clocked digital fixture to expose the
   result and measure execution, independently of UART. Report any extra
   pins or host activity used by these controls. Precomputed CRCs may
   isolate UART or framing and cannot pass this stage or the combined case.
3. **Combined target.** Respond to unit `0x11`, function `0x03`, for one or
   two registers in the in-range slice `0x0120` and `0x0121`. The 16-bit
   register values are `0xA53C` and `0x96E1`, respectively. Vary the starting
   register and length with the same image. Require correct replies for
   start `0x0120`, count 1 and 2, and start `0x0121`, count 1. Require
   silence for a wrong unit, a truncated request or invalid CRC. Follow
   these with valid traffic in the same armed session to test recovery.
   The engine calculates the request and reply CRCs at runtime. Duplicate
   payloads with differing checksums discriminate CRC checking. After
   ARM, the harness only acts as the serial peer. One baseline program
   must fit 128 words and need no ARM, reload, pause service or external
   state holding between requests. Record unsupported operations instead
   of claiming support for other functions, address ranges or error cases.

Record all incomplete and failed stages. Report code size, mutable state
and timing separately. Capacity is a candidate only if an otherwise viable
algorithm exceeds 128 words. If receiving the next byte destroys needed
state, an instruction store increase alone cannot establish that the problem
is resolved. A CRC-specific helper merits a prototype only if a staged
comparison shows it removing a concrete cost or state transfer. A large
combined-stage failure on its own cannot distinguish these alternatives.
Evaluate any candidate separately from the released RTL. Keep the submission
baseline, documentation and private draft associated with the existing layout.

Run executable baseline stages on the frozen RTL first. Replay passing or
decisive representative stages on the exact final functional gates where
possible. Preserve independent pin decodes and distinguish a tooling failure
from a DUT verdict. Any simulation adapter must leave the source netlist and
cell-model bytes unchanged and carry the existing compatibility evidence or
new qualification evidence. Gate results are functional without SDF.
