# AM230x receiver hand-in

The 375-word image receives all five bytes MSB first on pad 0. It checks the three fixed fields and compares the final byte with the low eight bits of the sum of the four received data bytes. It sends the received humidity byte once on pad 3 at 1 Mbaud. Pad 3 remains driven high between reports, and pads 0–2 remain inputs.

The receiver qualifies a long host start and uses bounded polling for the sensor response and the data edges. If the response is absent, it returns to looking for a host start with no UART output. A bad fixed field, checksum, or timed edge also returns to that search.

The receiver expects the cycle timings in PROFILE.md and needs to see idle high followed by a host start. It does not check the width of the trailing low after the checksum's last falling edge. Verification used the supplied Python execution model.

| Public case | UART start (ns) | Decoded byte |
| --- | ---: | ---: |
| First valid | 1,286,070 | 15 |
| Second valid | 2,817,030 | 213 |
| Incomplete | — | — |
| Final valid | 5,784,550 | 97 |

All three UART starts were within the public windows. The engine remained running with no fault. An additional model run decoded all 256 humidity values and stayed silent for 18 interleaved frames with missing responses, bad checksums, or incorrect fixed fields.
