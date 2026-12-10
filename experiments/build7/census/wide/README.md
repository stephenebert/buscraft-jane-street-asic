# Six and seven outputs from two engines

All three [supplementary checks](PLAN.md) passed using known, preassembled
values outside the scored draw. Each role occupies two engines. Engine 1
starts first and waits for engine 0 to drive pad 0 low. Its read-only alias
of that pad costs one logical input. A three-clock compensation aligns
their first writes. The public loader verifies each image and starts each
engine once. All fixture pins have passive pull-ups throughout.

| Role | Pads | Words, engines 0 + 1 | External result in order | CSV rows per model |
|---|---:|---:|---|---:|
| [AUD](evidence/aud/decoded.json) | 6 | 30 + 58 | 0x123456A5, 0x1234563C | 29 |
| [LPC](evidence/lpc/decoded.json) | 6 | 64 + 122 | Port 0x03f8 reads 0xa5, 0x3c | 65 |
| [Seven-segment](evidence/seven_segment/decoded.json) | 7 | 10 + 11 | Blank, 2, 5 | 5 |

For each role the 50 MHz RTL and frozen functional gate CSVs matched byte
for byte. The [unmodified external decoders](../external/README.md) read
the matching pad history on a 10 ns grid. All three checks rejected swapped
expected values. The [receipt](evidence/result.json) includes program and
capture hashes. These are functional simulations without SDF.

* **AUD** uses pads 0–3 for ascending data bits, pad 4 for the 2.5 MHz clock
  and pad 5 for nAUDSYNC. An eight-nibble destination precedes a low-byte
  update. This tests the decoder's address format only.
* **LPC** uses the same pins for LAD, LCLK and LFRAME#. At 2.5 MHz the
  programs emulate both sides of a read with ready on the first SYNC.
  LFRAME# rises 40 ns after START while LCLK is high. The installed decoder
  advances on this change, which shortens its START annotation. A separate
  rising-edge check verifies all 13 clocks of the read, including released
  LAD outputs on each second turnaround clock, then an idle clock. See
  [Intel LPC 1.1, Table 9](https://www.intel.com/content/dam/www/program/design/us/en/documents/low-pin-count-interface-specification.pdf#page=27).
  The result covers slow digital framing. A physical peer and nominal PCI
  clock timing are outside the test.
* **Seven-segment** drives common-cathode a–g in pad order. Both engines
  change their outputs on the same core cycles. Each digit lasts 2 µs,
  bracketed by blank levels. This tests code patterns and simultaneous
  transitions in the functional models.

## Reproduce from the repository root

Use the root of [`buscraft-review-50mhz-r2`](../../../../docs/current-release.md#check-the-tagged-checkout). With the [pinned decoder image](../external/README.md) installed, the first
command rechecks all saved traces and annotations offline. The second runs
Icarus Verilog in a fresh output directory with `B7_PHYSICAL` set to the
[frozen](../../blind/freeze.json) `Buscraft-physical.zip`.

```sh
python3 -B -m experiments.build7.census.wide.run experiments/build7/census/wide/evidence --verify-only
python3 -B -m experiments.build7.census.wide.run build/wide
cmp experiments/build7/census/wide/evidence/result.json build/wide/result.json
```
