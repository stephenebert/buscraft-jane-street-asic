# Transition caching changes the architecture decision

September 19, 2026. A two-entry transition cache matches or beats the frontier's
callback count in all 18 measured fixtures. Together with the weak mapped-area
result, this removes callback sharing as a convincing reason to select the
frontier as the main ASIC contribution. We are setting that role aside. The
algorithm, independent checks and negative measurements remain useful research.

## Measured result

| Fixture | Indexed callbacks | Frontier callbacks | Indexed with two-entry cache |
| --- | ---: | ---: | ---: |
| Clean I2C, 64 receivers | 3,124 | 52 | 52 |
| Two-byte I2C, 64 receivers | 4,634 | 78 | 74 |
| Glitched General Call, 8 receivers | 362 | 70 | 64 |
| Fragmented population, 64 receivers | 4,160 | 4,160 | 4,160 |

The other fixtures include clean General Call, a separate I2C glitch and twelve
seeded arbitrary four-state tables with active bus feedback. Every run compares
the complete per-tick receiver states, accepted pins, commands, delayed drives
and resolved bus with the independent deadline bank, indexed engine and
frontier. Four unit tests also pass, including 256 short input histories at
three output latencies and four cache capacities.

[transition_cache.py](../../../experiments/transition_cache.py) uses complete immutable
state and old/new pin vectors as keys. No diagnostic fields are dropped. Cache
entries do not cross runs or callback programs. The
[report](../../../experiments/transition_cache_results.json) records source hashes,
key comparisons, context accesses and all fixture outcomes.

This is functional memoization, an established simulation technique. For
example, [FastSim](https://pages.cs.wisc.edu/~wwt/fastsim/) and its
[framework](https://pages.cs.wisc.edu/~wwt/fastsim/FastSim_v2.html) reuse previous
state-dependent simulator results. We are using it as a stronger baseline,
not presenting caching as a new invention.

## What this does and does not establish

The cache still performs every indexed context update. On clean I2C it performs
3,124 protocol-context result writes; the frontier reports 163 region visits.
Those are different operations, with different widths and hardware costs.
The [interned-state comparison](frontier-stronger-baseline.md) explains why
comparing only N wide registers against a few regions would also be inadequate.

Cache fills are immediate in this functional study. A multi-cycle implementation
needs pending-miss coalescing, bounded result distribution and actual deadline
analysis. The result proves neither cached-engine throughput nor its area.
It establishes that callback count alone does not distinguish the frontier.

The broader useful capability remains simultaneous active virtual peripherals,
including their shared-wire feedback. The indexed engine already models that
capability. Its direct age-based dispatch and any future architecture require
their own prior-art assessment and physical implementation evidence.

## Reproduce

```sh
PYTHONPATH=experiments python3 -m unittest discover -s experiments -p test_transition_cache.py -v
python3 experiments/transition_cache.py --output experiments/transition_cache_results.json
```
