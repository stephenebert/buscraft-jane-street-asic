# One new capability query: firmware repair or chip limitation?

September 25, 2026. Declared before implementing or executing the G=6 query.

## Decision and claim

Develop one concrete capability: distinguish a demonstrated firmware repair
from a proven chip limit, and retain **unknown** when neither is established.
The proposed competition contribution is a usable, implementation-specific
diagnostic workflow. No new synthesis, timing-analysis or proof method is
claimed. Originality of the complete integration remains an argument to make,
not a result supplied by passing this experiment.

The [earlier SPI experiment](spi-capability-review.md) remains unchanged,
including its negative originality decision under its recorded criterion.
Ordinary dependency analysis predicted its results. We are reconsidering the
usefulness of the capability under an engineering-integration claim, not
relabeling that experiment as a novel method. Merely adding three status labels
to its old results would supply no new capability evidence.

## Fixed new question

Can the unchanged 20 MHz chip receive a full SPI command and meet the earlier
custom peer contract with **G=6**, a 300 ns gap from the last command sample
to the first response sample? This gap was explicitly left unclassified.

All other requirements from the [original plan](spi-capability-experiment-plan.md)
remain: return 0x80 for command 0xA5 and 0x00 otherwise; retain the received
byte for public host readback; 50 ns setup and hold; only drive MISO; release
before CS rises; complete paused without fault; no host assistance during the
transaction. These are synthetic, explicit requirements, not a commercial
device's specifications.

The primary matrix is 256 commands x phases {0,1,8,15}/16 core periods x
CS offsets {32,47} core periods: **2,048 transactions per image**. The core,
input synchronizers, clock, instruction memory capacity and pad model stay
unchanged. This samples four phases; it does not prove continuous coverage.
G=3 and G=7 historical results stay separate. Do not change the new gap, widen
input hold, remove readback, narrow command coverage or relax limits to rescue
a failed candidate.

## Ordinary comparator and pre-execution reasoning

Replay both prior 28-word images unchanged. The existing schedule derivation
places the early program's dependent MISO write at c+5T and the conservative
one at c+6T, where c is the first core edge at or after the last command rise.
For G=6, setup demands stability by L+5T. Thus the early image is predicted to
miss setup on A5 at the three nonzero phases and both offsets; the conservative
image is predicted to fail A5 at all four phases and both offsets. Other
commands already require the driven zero. These are predictions, not results.

A competent hand-written program may preclassify the seven-bit prefix and
shorten the final dependent path. One hypothesis is to branch on the final
input directly, then preserve the command through controlled MISO feedback
if the input cannot be sampled later. This is ordinary firmware reasoning,
not a claimed new instruction or automated discovery algorithm. Its legality
and full readback behavior must be checked at the public pins.

## Bounded search and independent test

1. Keep a log of every distinct attempted image, including failed candidates.
   Limit this pass to 32 images and one bounded implementation session. No
   production RTL changes or new protocol adapter follows from failure.
2. Use the existing instruction model for development. Freeze any selected
   image before the full independent RTL test. An independent waveform
   implementation must reproduce the declared contract without importing the
   model's waveform generator or verdicts. Check the waveform itself against
   the old generator separately and disclose that cross-check.
3. Load exact words through public pins and measure response, input readback,
   setup, hold, enables, ownership, release and completion for all 2,048 cases.
   Replay both ordinary comparator images with the same test.
4. Include a predeclared candidate mutation: change the prefix comparison from
   0x52 to 0x53 if prefix classification is used; otherwise replace the final
   conditional response write with a no-op WAIT. The complete transaction
   oracle must reject it. Do not omit this check because nominal bytes match.

## Outcomes and stopping rule

- **Demonstrated feasible:** one <=64-word image meets every requirement in
  the fixed RTL matrix; provide its exact words and smallest observed margin.
- **Proven impossible:** requires a sound argument covering every legal
  immutable image under the declared contract, checked against actual RTL and
  nonvacuous assumptions. Failure of 32 candidates cannot establish this.
- **Unknown:** search budget exhausted, proof unavailable, timeout, or neither
  complete witness nor valid exclusion. Tool or oracle disagreement is an
  experiment error and must be resolved or reported separately.

A passing repair establishes a new firmware capability result at G=6, not a
global optimum, a new formal method, measured developer-effort savings, or
originality by itself. If it offers no useful distinction beyond the existing
examples, keep it as supporting evidence and stop. No hardware expansion or
additional originality search is authorized by a negative result alone.

These are ideal digital simulations without SDF, analog pad behavior, jitter,
variable capture latency or silicon measurement. Existing source and results,
including the five unrelated I2C working files, must remain intact.

## Independent pre-execution review

Before any new image or G=6 run, a separate manual review supplied a simpler
ordinary repair: change early_compare word 12 from WAIT SCLK high (0x8006)
to WAIT 9 (0x2009). The preceding low wait completes at c-10T; this schedules
INBIT at c+T, comparison at c+2T and conditional SET at c+3T. The final MOSI
bit is first instruction-visible at c+T. Predicted A5 setup is 150 ns at
phase zero and 103.125/125/146.875 ns at phases 1/8/15. This exploits the
already fixed prefix timing and is not a general SPI guarantee. Test this
ordinary candidate first; there is no reason to add prefix/feedback machinery
if it succeeds. For it, the declared mutation replaces conditional SET at
word 15 with WAIT 0 (0x2000).

The independent oracle review also requires final release timestamp strictly
less than CS rise, matching the prose contract. The old bench's settled
ownership checks did not explicitly enforce that strict ordering. The new
test must audit input timestamps and reject a deliberately shifted first
reply edge (G=7 instead of G=6). Ordinary early_compare at G=7 is a positive
oracle control, separate from the primary G=6 matrix.

The user asked directly whether this idea is original. Primary sources already
cover program synthesis and no-program proofs: [Denali, section 1.3 and 6](https://rjoshi.org/bio/papers/PLDI2002.pdf)
and [Hu et al.](https://arxiv.org/abs/1905.05800). The answer is that the broad
method is established; this experiment evaluates a chip-specific capability,
not originality. Do not use a successful one-word repair as evidence of a new
mechanism or describe it as automatically synthesized.
