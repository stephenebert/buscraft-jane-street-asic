# SPI capability gate: declared before execution

September 21, 2026. This is the bounded follow-up to the provisional
[capability investigation](firmware-capability-review.md). Production RTL and
earlier experiments remain unchanged.

## Question and comparator

Can an exact-core, any-firmware impossibility report provide a distinctive,
practical contribution on a complete SPI transaction? The ordinary comparator
is a competent engineer's synchronizer/instruction dependency count plus a
specific program's instruction schedule. More passing cases cannot establish
originality. If that comparator predicts every useful result, retain the
checker as infrastructure and retire it as the submission's originality lead.

## Fixed peer contract

- Mode 0, MSB first; MOSI/MISO/SCLK/CS on P0/P1/P2/P3. Core period T=50 ns.
- Receive all eight command bits, then return 0x80 for 0xA5 and 0x00 otherwise.
  Preserve the received command for host readback.
- CS falls at 32T or 47T after the first instruction edge, plus a phase of
  0, 1/16, 1/2 or 15/16 T. First command rise is 12T later.
- First seven command high and low intervals are 12T. Let L be the eighth
  command rise. Its last MOSI bit is disclosed at L-T, with setup T. At L+2T,
  SCLK falls and MOSI changes to the complement of its last bit. This is a
  declared peer timing contract, not a universal SPI timing guarantee.
- First response rise is L+GT for G in {3,7,12}. Response high intervals are
  12T; the remaining response low intervals are 12T. Thus the low interval
  immediately before the first response is (G-2)T, always positive.
- CS rises 8T after the last response fall. Observe a further 32T before
  readback. No host assistance between START and the end of observation.
- Require active MISO at all eight response samples, setup/hold T/T counting
  changes in either value or output enable, no other driven pins, release
  before CS rises, correct readback, and fault-free paused completion.

The matrix has 2 programs x 256 commands x 3 gaps x 4 phases x 2 CS offsets =
12,288 cases. Inputs are applied before coincident core edges, and response
samples are observed after ideal RTL settling. This convention is not a
metastability or pad-timing guarantee.

## Program comparison and predictions

Both 28-word programs wait for CS, capture seven bits in a loop and the eighth
separately, compare RX with 0xA5, conditionally set MISO, then send seven zero
bits, release, wait for CS and pause. They differ only in instruction order:

- `early_compare`: INBIT, SKIPNE, conditional SET, WAIT SCLK low.
- `conservative`: INBIT, WAIT SCLK low, SKIPNE, conditional SET.

Let c be the first core edge at or after L. Ordinary scheduling predicts the
early program's high response at c+5T and the conservative one's at c+6T.
For G=7, early comparison should meet setup while the conservative program
should miss setup on 0xA5 at nonzero phase despite sampling the right byte.
Both should pass G=12. These are predictions, not recorded results.

## Any-firmware bound

Commands 0xA4 and 0xA5 have identical complete pin histories until the final
MOSI bit is disclosed. A half-cycle phase makes first capture e0=L-T/2.
The two-stage synchronizer and input-consuming instruction imply the earliest
different driven output is e3=L+2.5T. G=3 with setup T instead requires the
opposite response bits by L+2T. No single firmware image can satisfy both.

Check that reasoning with two copies of unchanged RTL sharing an arbitrary
1,024-bit immutable program and 147-bit initial state. Let SCLK and CS vary
arbitrarily but identically between copies. Include resolved pin feedback and
require driven opposite MISO values. Prove impossibility through e2; require
a satisfiable e3 control to catch vacuity. Common arbitrary state overapproximates
reachable prefix states. A satisfiable state alone does not prove a reachable
full SPI implementation. The real A4/A5 prefix supplies the common-state
embedding; the first suffix capture occurs after last-bit disclosure.

## Rejection and evidence

Reject the correctness result if the independent public-loader RTL bench and
word interpreter disagree on any sample, transition or reported status, if
solver assumptions are inconsistent, or if a check times out. Reject the
claimed schedule repair if early comparison fails any G=7 case. Reject the
originality lead if manual dependency/schedule analysis predicts the complete
useful result. Do not move the goalposts by claiming G=7 is globally optimal:
G=4,5,6 are deliberately unclassified. No physical throughput, general
protocol synthesis, novel proof method or selection probability is claimed.
