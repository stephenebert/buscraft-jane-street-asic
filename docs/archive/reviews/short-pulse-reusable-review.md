# A pulse requirement you can change and rerun

The short-pulse fixture now accepts a JSON recipe: choose the historical
driver, input delay and width, and the number of notifications the application
requires. It generates firmware, boots Linux, records the actual pulse and
compares concurrent UART against an isolated run. No firmware or testbench
editing is needed within the supported range.

This makes the experiment usable as a repeatable application acceptance check:
**does this configured input produce the notification my software requires?**
The runner keeps a failed requirement separate from a broken experiment.
It does not repair the driver.

## From a requirement to a decision

The developer's requirement is one rising notification per input pulse. Write
it down as `expect_notifications: 1`, choose the historical driver and timing,
then run the fixture. A qualified fixture with zero notifications is a useful
failure: the input arrived as requested, but the application contract was not
met. Keep that case rather than changing the expected count to make it pass.

Our 1,500 µs case fails this requirement; the otherwise identical 1,800 µs
case passes. A developer can reject the first configuration, inspect the
driver's capture/current-level decision, and save the recipe for later
changes. The related 1,200 µs trace below shows the causal sequence. It does
not prove every intervening width behaves the same way, and choosing a longer
pulse is not a driver repair. This is a worked scenario, not testimony from
an external user.

Those widths are tied to this fixture's bus schedule. In the retained 1,500 µs
case, GPIOA is sampled **1,594.975 µs after the rising edge**. In the 1,800 µs
case it is sampled **1,599.975 µs after the edge**: the raw RPC trace contains
one extra 5 µs idle query between the INTCAP and GPIO transfers. The roughly
1,595 µs interval is an observed model result, not a fixed chip latency or a
minimum pulse-width guarantee.

The [declared fixture](../../../experiments/short_pulse_linux/plan.json) uses a
20 MHz core and 100 core clocks per I2C half-period. After the first parent
handler returns, the guest requests 1,000 idle queries of 100 clocks each,
providing a 5 ms observation horizon. Those 5 µs queries can interleave with
later interrupt-service transfers. Bus and query operations advance simulated
time; Linux CPU execution and IPC waiting do not. A physical controller or a
different scheduler can therefore move the register-read boundaries.

## Three new boots

The requirements were declared before execution. For the repaired historical
driver, the source and current digital model predict that an early 1500 us
pulse will be missed and an 1800 us pulse will be delivered. We deliberately
requested one notification in both cases to exercise a useful failure report.
The third case was explicitly exploratory, with no required count.

| Driver | Delay / width (us) | Required notifications | Observed | Requirement result | Complete UART frames |
|---|---:|---:|---:|---|---:|
| Both historical repairs | 10 / 1500 | 1 | 0 | **Unmet, retained** | 193 |
| Both historical repairs | 10 / 1800 | 1 | 1 | Met | 218 |
| Historical old driver | 1300 / 1800 | None declared | 1 | Observed-only | 235 |

All three fixtures qualified: the generated pulses matched their timing
declarations, ordinary GPIO reads completed, final pending interrupts cleared,
and all 646 complete UART frames decoded correctly. UART output values,
enables and transition times matched three isolated references over the full
observation intervals. Partial final frames are excluded from the counts.
The overall command returned **2**, preserving the unmet requirement.

The independent checker rejected 33 corrupted-evidence controls and accepted
four positive controls, including a qualified disagreement and an observed-only
case. Five recipe unit-test groups cover bounds, precision, invalid modes,
requirements and altered frozen inputs. These are checks of this workflow,
not a new general verification method.

## Use it

```sh
python3 -B -m experiments.short_pulse_linux.recipe create \
  --id my-pulse --driver complete_fix --delay-us 10 --width-us 1800 \
  --expect-notifications 1 --output build/my-pulse-recipe.json
```

The [experiment instructions](../../../experiments/short_pulse_linux/README.md#check-another-timing-requirement)
give the full execution command and required local dependencies. The
[three-case recipe](../../../experiments/short_pulse_linux/example_recipe.json)
includes the intentional unmet requirement. Each case selects an explicit
count or `observed_only: true`; the latter never claims a passed requirement.
The runner freezes the recipe, expanded plan, programs, sources and binary
identities before execution and checks them afterward. It refuses an existing
output directory and retains raw failures.

Supported inputs are 1–20 cases, delays and pulse widths of 0.05–2000 us in
0.05 us steps, and pulse, persistent-high or no-event modes. The device,
first INTFA read-address ACK anchor, two pinned historical drivers, clock,
bus speed, GPIO configuration and UART payload remain fixed. Another device,
register boundary or driver needs an explicit fixture change and review.

## Read the waveform

![Captured high, read low, no rising event](../../figures/short-pulse/short-pulse-observed.png)

The modeled MCP23017 captures a 1200 us pulse high, but the repaired historical
driver later reads GPIOA low and delivers no rising notification. This figure
uses one **original** 20-case observation, not one of the three new recipes.
The first 1.85 ms after the INTFA ACK is shown. Input, IRQ and independently
decoded UART intervals share the same linear simulation-time axis. Read boxes
show explicit model snapshot/clear instants. Figure source, exact data and
recreation instructions are [retained together](../../figures/short-pulse/README.md).

## Evidence and limits

- [New audit and controls](../../../results/short_pulse_reusable.json).
- Portable source/observation archive (`results/short_pulse_reusable_evidence.tar.gz`):
  620,186 bytes, SHA-256 `452253a6574ec7ed45c31803da27fb06c9091a84fb1b735561b55b7371df7019`.
- [Restoration receipt](../../../results/short_pulse_reusable_verification.json):
  155 files, including 99 source files, and all three Linux wire cases and
  UART pairs independently re-audited; the unmet requirement remains unmet.

```sh
python3 -B tools/short_pulse_recipe_evidence.py verify
```

Restoration checks retained observations; it does not run Linux or the simulator.
Generated boot binaries are omitted. Their identities and the full local audit
are retained, but restoration cannot recheck those omitted bytes.

Execution started at parent `78f55fa9443741f34105766d1ee26a02d9eefed4` plus
the new files, bound by the 99-file frozen source manifest. It reused the
accepted local simulator image, kernel and driver modules; it rebuilt the
unchanged kernel fixture and experiment guest. This was not a fresh kernel
or container build. The manifest identifies executed code independently of
subsequent documentation edits.

The Buscraft RTL matches baseline `39baefd6d366a2acd9d109141b951e8599530738`.
The original 20-case plan, result and archive, both SPI evidence archives and
the baseline release ZIP are unchanged. This supplement does not replace them.

These are RTL results with an ideal digital peripheral. Bus, loader and
declared idle operations advance the shared simulated clock; Linux CPU/IPC
waiting does not. They establish neither physical pulse-width limits nor
a newly discovered current Linux defect. There are no SDF delays, board or
silicon measurements, or developer-preference results.
