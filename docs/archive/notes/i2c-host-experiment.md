# I2C receiver agreement: simulation and host benchmark

September 19, 2026. Behavioral software experiment. No RTL or physical measurements.

## Decision rule

This experiment can weaken the case for a dedicated monitor, but cannot select
an ASIC architecture. If the compiled 64-receiver bank processes the clean,
faulty, and adverse captures in less than their modeled capture duration, host
decoder throughput is not a reason to implement this monitor on the chip for
these workloads. Keep capture, diagnosis, and failure reproduction as software
experiments and defer dedicated monitor RTL. A slower result would call for
host optimization and a concrete application requirement, not establish an
ASIC advantage.

This rule was written after exploratory Python measurements and before the
compiled bank measurements were integrated. It is not a preregistered study.
Acquisition bandwidth, physical receiver fidelity, sustained streaming memory,
and a named standalone requirement remain separate gates. No hardware claim
passes on this experiment alone.

## Result and decision

The compiled 64-receiver bank processed **4.44 to 5.37 million changed pin
batches per second** on this arm64 macOS machine with Apple clang 17 and `-O3`.
It used 12% to 44% of the modeled capture duration across the four workloads.
Those measurements include capture parsing and full output collection, but
exclude the physical acquisition and transport path. They are host benchmark
results, not demonstrated end-to-end real-time monitoring.

| 64-threshold workload | Python intervals, M batches/s | Python bitmasks, M batches/s | C++ flat bank, M batches/s | Peak intervals / bitmask states |
| --- | --- | --- | --- | --- |
| Clean writes | 0.326 | 0.312 | 4.760 | 1 / 1 |
| Extra clock pulses | 0.287 | 0.277 | 5.372 | 2 / 2 |
| Increasing pulse widths | 0.024 | 0.084 | 5.165 | 64 / 10 |
| Seeded dense pulses | 0.032 | 0.065 | 4.437 | 45 / 18 |

The Python interval representation is roughly 19 times faster than the Python
bank on clean traffic, yet ordinary compiled code is much faster than either
Python representation. The bitmask representation reduces fragmentation work
without preserving adjacent ranges as separate state records. Neither result
supports a silicon efficiency or originality claim.

**Decision: retain this as host diagnosis and verification tooling and retire
the dedicated agreement monitor as the main submission design.** The defined
CPU-throughput rejection gate passed even on the adverse workload. There is
no established acquisition, power, or standalone requirement that reverses
that decision. The search for a distinctive programmable ASIC mechanism
remains open.

Validation passes 28 unittest methods, including 4,096 exhaustive short
two-wire histories and 500 random histories against independent filter timers,
the same-sized bitmask comparisons, compiled differential checks, and causal
endpoint width sweeps. These are bounded checks, not a general formal proof.

In the six-tick fault fixture, the first semantic split is normalized tick
2966, at the end of the injected SCL low run from tick 2960 to 2966. Thresholds
1..6 have counted five data bits while thresholds 7..8 have counted four. The
eight-tick delayed observer cannot report that before tick 2974, plus any
processing and transfer delay. The target with threshold seven later emits
`0x05`; its ACK, rather than a hardcoded stuck-line flag, holds SDA low.

## Causal failure fixture

[TI SCPA069, section 2](https://www.ti.com/lit/pdf/scpa069) describes an extra
clock edge accepted by one endpoint and rejected by another, corrupting data
and potentially leaving I2C stuck. Our [simulator](../../../experiments/i2c_bus.py)
models that mechanism with a complete START, address `0x50` write (`0xA0` on
the wire), one data byte `0x0A`, and a STOP attempt.

The controller, target, and injector each request open-drain pull-low actions.
Their combined drive intents determine the bus. Each endpoint reacts only to
its own causal filtered pins. The target asserts ACK after its eighth falling
edge and releases it after its ninth falling edge. The controller counts its
observed clock edges, changes data during generated low phases, and attempts
STOP even on NACK. This deliberately specified controller is not a validated
model of an RP2040, STM32, or other commercial part.

The controller filter threshold is five ticks and the target threshold seven.
Both wires have the same threshold within each endpoint. A pulse lasting
exactly the threshold is accepted. Deadlines execute before raw changes at the
same tick. The initial bus is known stable idle. Ten nanoseconds per tick is a
chosen simulation scale, not a chip frequency or physical resolution claim.

| Injected SCL low pulse | Target data | Final bus behavior |
| --- | --- | --- |
| None | `0x0A` | Target releases ACK and observes STOP. |
| Width 1 through 4 ticks | `0x0A` | Both reject the pulse; bus releases. |
| Width 5 or 6 ticks | `0x05` | Controller counts an extra rise; target holds ACK waiting for a missing falling edge. |
| Width 7 through 50 ticks | `0x02` | Both accept the extra clock; bus releases with corrupted data. |

Agreement is not correctness. A passive report also does not say what would
happen if a hypothetical receiver drove a different ACK onto the bus. Only the
two actual simulated endpoint policies determine the captured future. The
stuck result is a finite observed hold with no remaining scheduled recovery;
there is no assertion about a real device's reset or timeout behavior.

The independent passive oracle reproduces actual target byte values and
timestamps after subtracting its filter delay. Tests also compare controller
ACK samples and reconstruct every raw pin transition from driver intents.

## Equal-output comparisons

The [benchmark](../../../experiments/benchmark_i2c.py) compares:

- Adjacent threshold intervals sharing complete decoder state.
- State-keyed membership bitmasks sharing nonadjacent threshold settings.
- A flat Python receiver bank using the same dwell normalization.
- An independently coded compiled C++ receiver bank using that normalization.

All four produce the same timestamped START, repeated START, byte, ACK/NACK,
and STOP receipts with threshold masks; first semantic disagreement; and
complete final states. Receipts are retained before equal states merge.
The flat banks do not pay for interval splitting or separate filter counters.
An additional two-setting Python bank models the smaller task of inspecting
known thresholds 5 and 7. It is labeled separately because its outputs cover
fewer receivers. A compiled grouped or SIMD bank is still unmeasured.

Workloads include clean writes, writes with repeated six-tick extra clocks,
increasing pulse widths that fragment intervals, and seeded dense random
pulses. These are declared synthetic workloads, not a statistical model of
real-world noise. Thresholds 1..8 exercise the narrow example; 1..64 is a
scaling stress study, not 64 validated device settings.

The measured host path starts from resident capture bytes and includes parsing,
capture validation, dwell classification, decoding, and retained output
records. File I/O, capture generation, physical acquisition, USB transfer,
independent checks, hashing, and JSON formatting are excluded. Python timing
keeps garbage collection enabled. Warmup and batched repeated samples reduce
short-timing noise. Python allocation peaks are measured separately with
`tracemalloc`; they are not chip storage estimates or process RSS.

The binary capture has a 24-byte header and nine bytes per changed pin batch:
an absolute 64-bit timestamp and two pin bits. This is an explicit transport
encoding, not a lower bound. Its header includes the observed end timestamp;
a stable tail of at least the maximum threshold is mandatory. EOF alone does
not prove pending pulses survived. The offline implementations materialize
the complete capture. Calculated lookahead occupancy excludes decoder state,
output receipts, classification storage, and queues.

## Reproduce

Python 3.9 or newer and a C++17 compiler are sufficient. No third-party Python
packages are needed. Run from the repository root:

```sh
python3 -m unittest discover -s experiments -p 'test_i2c_*.py' -v
python3 experiments/benchmark_i2c.py
```

The benchmark compiles with `c++ -std=c++17 -O3 -Wall -Wextra -pedantic` into
the ignored `build` directory. `--skip-cpp` explicitly omits that baseline if
no compiler is available. `--frames`, `--repeats`, and `--minimum-seconds`
control workload size and sampling; the JSON records them and the environment.
The [results](../../../experiments/i2c_results.json) include checksums, timing ranges,
buffer/output sizes, capacity failures, and all decision-relevant limitations.
The [clean](../../../experiments/i2c_clean.json) and
[faulty](../../../experiments/i2c_false_clock.json) fixtures include the raw pins,
filtered endpoint pins, and causal drive log. Their `.capture` companions are
replayable inputs to the host analyzers, not yet physical waveform programs.

## Physical validation still required

Measure the acquisition path and transport with a chosen fixture. Use documented
receiver settings on actual devices and check their behavior against captured
pins across pulse widths and sampling phases. Filter threshold, propagation
delay, per-wire differences, cascaded analog filters, and reset state need
device-specific modeling. Report physical uncertainty from those measurements;
do not assign an unmeasured one-tick error bar or turn simulated timestamps
into certified nanosecond boundaries. Logical agreement does not establish ACK
deadline compliance, analog setup/hold margins, or protocol correctness.
