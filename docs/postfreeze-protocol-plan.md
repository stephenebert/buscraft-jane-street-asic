# PS/2 and Wiegand experiments declared before firmware

Declared November 24, 2026, before either firmware generator or experiment was
implemented. This plan will be committed separately; execution reports must
record its commit and SHA-256. Later changes must be recorded as amendments,
with failed and incomplete attempts retained.

## Purpose and fixed hardware

Demonstrate two additional output protocols by downloading new programs after
the hardware freeze. Use the production assembler and instructions only. Do not
change RTL, the assembler encoding, layout, clock constraints, or the two-engine
architecture. This is not a comparative or blind held-out benchmark.

The hardware is the 40 MHz 8x4 circuit at
`7618e9259abf21a20e74d1504e342b2a3f5e75df`, standard Tiny Tapeout run
`45102735164`. Every execution uses either those RTL bytes or the exact final
functional routed netlist SHA-256
`c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680`.
Application gates use the hash-checked standard-cell models without SDF. These
tests establish digital behavior, not pad delays, board operation or silicon.

A search of tracked source found no PS/2 or Wiegand implementation. The earlier
6x4 architecture explicitly lists PS/2 as unimplemented. EEPROM already has
extensive coverage; 1-Wire and SWD have prior modeling. Neither new protocol is
described as an independently selected or previously unseen challenge.

## PS/2: keyboard device-to-host bytes first

Sources: [Motorola/NXP AN1723, pp. 7-10](https://www.nxp.com/docs/en/application-note/AN1723.pdf),
[Microchip ECE1117, p. 61](https://ww1.microchip.com/downloads/aemDocuments/documents/CPG/ProductDocuments/DataSheets/ECE1117-Data-Sheet-DS00001860E.pdf),
and [Digilent PmodPS/2 manual, pp. 2-3](https://digilent.com/reference/_media/pmod:pmod:pmodPS2_rm.pdf).

Scope: a bounded one-byte keyboard-to-host transmitter, reloaded between frames
through the ordinary public loader. P0 is Clock and P1 is Data. Both outputs use
only low or high impedance with digital pull-ups. Wait for an idle bus before
starting. Initial host Clock-low inhibition is supported. Host intervention
during a frame and host-to-device commands are explicitly unsupported and will
be exercised as a limitation, not silently excluded.

Good byte sequence: `00 FF 55 AA 1C F0 1C E0 14 E0 F0 14`. This covers bit
patterns and A / extended-Control make-and-break scan-code bytes. Each byte
must independently decode as 11 falling-edge samples: start 0, eight bits LSB
first, odd parity, stop 1. Target 40 us high and 40 us low, accepting measured
halves of 30-50 us. The initial Data fall must precede the first Clock fall by
5-25 us. Later actual Data changes must occur during Clock high, at least 5 us
after its previous rise and 5 us before its next fall. Unchanged bits need no
artificial transition. Before transmission, qualify both lines high for at
least 50 us, polling faster than the specified host-inhibit duration; report
the actual polling resolution.

Run that byte sequence on both engine placements in both models. Also run, on
both placements and models, a pre-frame 200 us host inhibition and three faulty
firmware controls: flipped parity, stop 0, and 20 us Clock halves. The independent
decoder must reject each for its intended defect. Finally hold host Clock low
mid-frame for 2 ms: retain and decode the interrupted trace, and explicitly
report the lack of abort/retry support rather than treating it as a working
keyboard. A successful bounded transmitter is not a complete PS/2 device.

Not covered: host command receive, ACK/resend/reset/LED commands, keyboard
matrix, typematic behavior, real OS keyboard-driver integration, 5 V wiring,
pull-up sizing or analog edge compliance.

## Wiegand: 26-bit reader-to-panel output second

Sources: [Nedap H10301 format](https://support-us.nedapidentification.com/hc/en-us/articles/9392901329692-Wiegand-format-and-Protocol-for-the-Transit-Ultimate),
[Farpointe, Understanding Wiegand, PDF p. 7](https://farpointedata.com/downloads/pr/Understanding_Wiegand.pdf),
and [XPR BIOC3 manual, PDF p. 17](https://www.xpr-solutions.com/wp-content/uploads/2021/03/XPR-BIOC3_Manual_EN_vc1.pdf).

Scope: one 26-bit H10301 credential per program, P0=D0 and P1=D1. A low pulse
on D0 encodes zero; a low pulse on D1 encodes one. Lines idle released, never
low together. Send leading even parity over the first 12 payload bits, 8-bit
facility and 16-bit ID MSB first, then odd parity over the last 12 payload bits.
Target 50 us low and 2,000 us falling-edge-to-falling-edge intervals. Accept
45-55 us low and 1,900-2,100 us onset intervals for the nominal profile, and
separately check Farpointe's published SIA guideline windows (20-100 us pulses,
200 us-20 ms intervals). Report high gaps as well as onset intervals because
vendor terminology differs. This does not claim universal reader compatibility.

Good (facility, ID) vectors: `(0,0)`, `(0,1)`, `(128,0)`, `(170,31527)`,
`(255,65535)`, `(170,21845)`. The first four cover all leading/trailing parity
combinations. The XPR worked example `(170,31527)` must independently match
`11010101001111011001001110`. Each capture must contain exactly 26 nonoverlapping
pulses, the expected decoded fields and parity, accepted timing, and final idle.
Run all good vectors on both engine placements and both models.

On both placements and models run separate faulty firmware controls: flipped
leading parity, flipped trailing parity, a truncated 25-bit frame, simultaneous
D0/D1 assertion, and a 5 us pulse. Require rejection for the intended reason.

Not covered: Wiegand input, RF/card reading, panel authorization, 34/37-bit or
keypad formats, LED/buzzer/hold signals, voltage/current/cable qualification or
physical-reader interoperability.

## Evidence and success rules

Upload through the public UI/UO handshake and configure/read back routes; do not
initialize internal DUT memory or replace firmware with testbench pin behavior.
Capture timestamped external drive, output values, output enables and resolved
pin changes. The independent decoder must import neither firmware generators
nor the DUT's model, and must check the low/release contract from raw OUT/OE.

Record every selected case and attempt, exact source and tool hashes, immutable
hardware identity, program words (maximum 128), image hashes, decoded fields,
timing extrema and rejected controls. Compare RTL/gate captures and disclose
any differences. A mismatch, timeout, rejected good frame or undetected bad
frame is a failed experiment requiring investigation, not a reason to remove
that case. Unsupported mid-frame PS/2 behavior is reported separately from the
nominal pass count. Preserve all unsuccessful attempts.

After evidence exists, add a compact measured-results table and limitations to
the full 8x4 paper, then align Overleaf, the exported PDF/source, reviewer guide
and private draft release. Preserve historical assets and hardware tags. Run
locally; both repositories remain private, the review release remains a draft,
and the Actions budget remains $0.
