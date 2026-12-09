# Historical 20 MHz MCP23017 walkthrough

For the selected 50 MHz design, start with the [reviewer guide](../../docs/reviewer-start.md).

The player explains the effect-aware peripheral breakpoint in 108 seconds.
It uses authentic recorded data from the standard reviewer's MCP23017 experiment:
same returned byte, different interrupt effect; selected continuation; old and
upstream-fixed diagnostic ranges; stale authorization; and the capable ordinary
callback's equal application outcomes.

The animation is a presentation of recorded digital evidence. Playback never
executes firmware, changes a selected interpretation or substitutes a physical
board demonstration. The waveforms plot recorded public pin transitions. The
presentation clock and the experiment's 20 MHz core-cycle clock are labeled
separately. There is no synthesized voice recording: the complete narration is
visible, available as a transcript and exported as WebVTT captions.

Generate only after the reviewer has produced `mcp23017/report.json` and its
sibling `mcp23017-audit/audit.json`:

```sh
python3 -B demo/judge_walkthrough/build_page.py \
  --mcp-result build/reviewer-run/result/mcp23017 \
  --output build/reviewer-run/result/judge-walkthrough
```

The output directory must be new. Generation runs the existing complete MCP
viewer validator, verifies the original artifact hashes and independent audit,
and binds the experiment's source snapshots to the current checkout. Missing,
altered or mismatched evidence stops generation. Outcome numbers and event
cycles come from the validated run. No completed run is bundled in this source
directory, and no prior build result is used as a fallback.

The Python integration API is:

```python
from demo.judge_walkthrough.build_page import generate, audit
receipt = generate(output_dir, mcp_result_dir)
assert audit(output_dir, mcp_result_dir) == receipt
```

It emits `index.html`, `evidence.json`, `captions.vtt` and `receipt.json`.
The HTML embeds its CSS, player code and selected evidence, so the player itself
works offline. Full evidence links use relative paths into the adjacent reviewer
packet. The receipt binds the source, report, audit and generated artifacts.
The read-only `audit` reconstructs the exact page, evidence JSON and captions
from the validated experiment; updating a forged file's hash cannot make it pass.

Run source-level presentation checks with:

```sh
python3 -B -m unittest demo.judge_walkthrough.test_build_page
```

The walkthrough is separate from the new 64-word autonomous trigger recipe.
This effect-aware reply experiment uses its own existing 63-word program. Neither
program places semantic device models or model comparison inside the ASIC.
