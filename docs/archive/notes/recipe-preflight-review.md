# A reusable check for the firmware a developer actually requests

2026-10-04. The practical addition is a command that accepts a supported I2C
register-trigger recipe, compiles or accepts its exact instruction image, and
qualifies it against 120 actual RTL/public-loader bus histories. It returns
firmware and independently decoded pin evidence without requiring a developer
to edit the simulator. It preserves rejected candidates and shows their failing
cases. The previous release, production RTL and repaired compiler are unchanged.

The [usage guide](../../../experiments/recipe_preflight/README.md) describes the command,
public Python API and exact limits. The result receipt (`results/recipe_preflight.json`, not included)
records the measured outcomes. Execution used source revision
`f102d87e234f02d3fc62035b7a1cca03aeed3c2a` and the existing pinned Linux ARM64
runtime `sha256:11283d3f8cb90e914605d851c0581cff892179e79b220c313f67fa6bdb251c69`.
Dependencies were reused for this experiment; this was not another fresh
dependency build. Simulations used the local CPU through Docker, with network
disabled and source mounted read-only.

## Practical example

A developer changes the requested register from `0x0f` to `0x0e` but still has
the old instruction file. Passing that file as `--candidate` checks what will
actually be loaded. In our retained control, it compiled successfully but
missed the requested event and also triggered for the wrong register in some
other histories. Qualification rejected it in 66 of 120 histories. The
correct program passed all 120. This is a deliberately selected configuration
mismatch, not a newly discovered real-device bug.

A second control uses our original, already known defective 61-word program.
It could keep counting clocks after the controller NACKed the first read byte.
Later traffic could therefore trigger an event intended for a second read byte
that never arrived. The checker rejected 24 of 120 histories. The unchanged
repaired 64-word program passed all 120, both when compiled by the command and
when supplied as an external HEX image.

The new evidence page plots recorded outputs for these cases. For example, in
`lifetime-short_unrelated_stop-h5000000-p0`, the original program raises P2 at
460.225001 microseconds after arming while the repaired program remains quiet.
The independent decoder finds no qualifying second-byte event in that history.

## Fresh recipe adaptations

The [plan](../../../experiments/recipe_preflight/study-plan.md) and task specifications
were frozen before task execution. Two fresh AI operators received the same
requirements. Each committed all four initial recipes before either operator
could run task checks. One used the CLI; the other used ordinary Python with
the same new qualification API, compiler, simulator, oracle and reusable helpers.

| Task | Address | Pointer | Byte index | Falling data edge | Words | Outcome per interface |
| --- | --- | --- | --- | --- | --- | --- |
| T1 | 0x76 | 0xf7 | 0 | 1 | 54 | 120/120 |
| T2 | 0x77 | 0xf7 | 1 | 8 | 61 | 120/120 |
| T3 | 0x08 | 0x00 | 0 | 8 | 57 | 120/120 |
| T4 | 0x2a | 0xff | 1 | 1 | 61 | 120/120 |

T1 and T2 take their address/register-read structure from the official
[Bosch BME280 datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf).
They are generic trigger configurations, not complete sensor models or native
BME280 driver demonstrations. T3 and T4 are synthetic boundary examples.

**The interface comparison tied.** Both operators produced four correct first
requests, four qualified task packets and zero recipe repairs. Neither reported
an infrastructure failure or scope violation. Corresponding programs and all
120 raw traces were identical between interfaces for every task.

This confirms that the common tool supports reusable configuration. It does
not demonstrate that its CLI prevents more mistakes than scripting it. Because
both arms use our new qualification engine, it is not a head-to-head comparison
against an independent competing product. These eight AI task outcomes do not
measure human productivity or a developer's purchasing preference.

## Verification and preservation

Twenty-one focused tests passed for strict input handling, no-overwrite
behavior, declared coverage, legal frame decoding, byte selection and event
windows. An independent reviewer re-audited all four control packets and all
eight adaptation packets. Runtime receipts match the declared local offline
image; execution requests match the retained initial files.

Five copied-evidence controls were rejected: a missing raw file, altered raw
event, mismatched external recipe, changed candidate HEX and a fabricated event
whose raw-port aliases, summaries and hashes had been updated consistently.
The last test exercises the semantic checker beyond simple hash consistency.
These are evidence-integrity tests, not attacks against an external system.

The original 822-file preservation baseline, Git HEAD and index tree remain
unchanged. The previous consolidated release remains clean at
`b216a9c991167b575b586b2ba73fa4dc49a43fc2`. This work was developed in a separate
local checkout and was not folded into that frozen release packet.

## Reproduce and inspect

The command in the usage guide produces a new per-request packet. To re-audit
one retained packet against a separately supplied intended recipe:

```sh
python3 experiments/recipe_preflight/audit.py PACKET_DIRECTORY \
  --expected-recipe REQUEST.json --output NEW_AUDIT.json
```

To rebuild this local review from the retained pilot and control directories:

```sh
python3 experiments/recipe_preflight/review.py \
  --pilot build/recipe-preflight-pilot-01 --controls build \
  --output build/recipe-preflight-review-new
```

The finalized page and receipt are under `build/recipe-preflight-review-02`.
The earlier `review-01` is retained; version 02 additionally validates each
runtime/launcher receipt and first-request timing barrier in the review code.
Neither revision changes execution data, task requirements or scoring outcomes.
The copied-evidence checks and their receipt are under
`build/preflight-evidence-audit-01`.

The reason to choose this addition is a repeatable check of a newly requested
trigger and its actual firmware before trying it on hardware. The remaining
unproven claim is better debugging or adoption outcomes than capable independent
alternatives. This work does not establish a novel verification algorithm,
universal correctness, analog operation, silicon behavior or award probability.
