# DALI control gear hand-in

`firmware.py` assembles 194 words for one engine. It decodes the forward address and data MSB first from pin 0, checks the Manchester start and data pairs and the four high stop halves, and stores DTR0 on a valid `A3` frame. After a load, command `98` at address `01` returns DTR0 as a native eight-bit backward frame. Address `03` is silent. Rejected frames leave DTR0 intact and the receiver qualifies a high idle interval before looking for another start.

The backward frame begins about ten half-bits after the full query. Pin 0 drives low through output enable and releases for every high. Pins 1–3 remain inputs. The engine resumes listening after each reply.

## Verification

The public Python model produced the expected `A5`, `99`, and `12` replies, with exact nominal Manchester edge spacing and turnaround inside the required window. It stayed silent for the wrong address and showed no overlap between peer drive and firmware drive. The engine remained running without a fault. Local model tests also verified rejection and recovery after bad start, data and stop halves, preservation of DTR0 after corrupted loads, and replies containing `00`, `FF`, and `81`.

## Known limits

Receive timing uses the fixture's 20,833-clock half-bit and a fixed phase from the detected start. Data halves are checked at two sample points. Stop, recovery, and turnaround checks are periodic, so brief glitches between samples can pass undetected. The responder assumes the peer stays released throughout a backward frame. Other commands, other addresses, and multi-device operation are outside the implemented profile. Verification used the Python model because a local `vvp` executable was unavailable.
