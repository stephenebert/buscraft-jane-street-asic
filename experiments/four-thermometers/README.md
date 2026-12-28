# Four thermometers, one temperature, three readings

I set four simulated thermometers to −0.5 °C. All four answered. Linux 7.3.8 reported zero for one of them and −0.437 °C for another.

Here are the readings on page 4 of the paper. In [the sample log](primary.csv), look for case `0fd159c83fbe`, sample 3. The last two columns below come from the same run. For sample 4 I swapped the low limits within each pair.

| Engine | Driver | Low limit | Reply (hex) | Linux reported | After the swap |
|---|---|---:|---|---:|---:|
| 0 | LM77 | −10 °C | `FFF8` | −0.5 °C | 0 °C |
| 1 | LM77 | +10 °C | `FFF9` | 0 °C | −0.5 °C |
| 2 | LM92 | −10 °C | `FFC0` | −0.5 °C | −0.437 °C |
| 3 | LM92 | +10 °C | `FFC1` | −0.437 °C | −0.5 °C |

## Where did the zero come from?

The LM77 puts three alarm bits below the temperature. At −0.5 °C with the low alarm off, the reply is `FFF8`, or −8 as a signed 16-bit number. Turn on the alarm and the reply becomes `FFF9`, or −7. The driver divides by eight to drop the alarm bits. C rounds the quotient toward zero, so −7 divided by eight gives zero.

The LM92 goes from −64 to −63. The same division gives −7 temperature counts instead of −8. Each count is 62.5 millidegrees. Linux reports −437 millidegrees.

I [changed both drivers locally](conversion.patch) to clear the three bits before dividing. I got −0.5 °C on all four. The pin recordings matched byte for byte across the two builds. I have no upstream confirmation.

## How did the engines know which thermometer to imitate?

I started four ARM virtual machines in QEMU. Each ran one Linux driver on its own I²C bus. All eight wires went to one simulation of Buscraft. I loaded the same [328 instructions](target.hex) on all four engines.

The [program](target.py) knew the two possible drivers and the sequence I wanted to test. Only the launcher knew which driver was on which bus. Both drivers first asked for register `01`, then `00`. I started at 0 °C with the low alarm on so both thermometers could truthfully reply `0001`. The third request gave the driver away. The LM77 driver asked for `03`, the LM92 for `00`. Neither had written a limit yet.

That starting temperature mattered. At 32 °C the temperature fields would have been `0200` and `1000`. The engine would have had to choose before Linux gave it a clue. I [checked the saved requests](audit.json) for that example. I didn't run a 32 °C trial.

## What I counted

I [wrote down my predictions](PROTOCOL.md) and [recorded the input hashes](freeze.json) before the [local draw](draw.json). The [assignment](key.json) determines the driver and limit order on each bus. The hashes have no independent timestamp.

I ran two assignments on both RTL and the functional routed gates from Build 7. Each run used four Linux guests. I repeated each run with the conversion change.

| Linux 7.3.8 | Boots | Successful reads | Wrong readings | I²C transfers |
|---|---:|---:|---:|---:|
| Original drivers | 16 | 96 | 16 | 416 |
| Local change | 16 | 96 | 0 | 416 |

All 16 errors came at −0.5 °C with the low alarm on. At +0.5 °C both drivers got the right answer either way. The [scorer](check.py) checked the bus traffic and console readings against the predictions. The [results](draw1/results.json) include all eight runs.

I tested a fixed sequence of settled temperatures and limits. The firmware counts limit writes to advance through the sequence. The adapter skips guest idle time. Nothing here measures a physical sensor or board.

## Two separate checks

- The four buses overlapped, but the LM77 driver read more registers before asking for the cold temperature. In a [second run](alignment.md) on functional gates I held each limit write until all four were ready. The four cold replies then shared every clock pulse. [Those 48 readings](aligned.csv) and [their clock times](aligned1/aligned.json) are separate from the table above.
- I [replayed the two original controller schedules](delay1/replay.json) with fast, typical and slow cell delays on the routed gates. All 624 exchanges matched. The replays used recorded requests, with no Linux guests running. The model uses behavioral SRAM and nominal interconnect. Five SRAM timing-check sections were removed and Icarus skipped 3,044 more per run.

## Check the recordings

From the repository root, run the following with Python 3.9 or newer.

```sh
python3 -B experiments/four-thermometers/verify.py
```

The [verifier](verify.py) assembles the program, decodes the saved pin transitions, compares the replies with the Linux console logs and checks both CSV files. It also runs the instruction interpreter on the two original RTL schedules. It doesn't boot Linux or run a gate simulation. In [recordings.zip](recordings.zip), start with `draw1/0fd159c83fbe/`. Compare `pins.csv` and `exchange.jsonl` with each lane's `linux-console.log`. The consoles print millidegrees Celsius.

I kept the [harness](trial.py), [pin bench](bench.sv), [guest](guest.c) and build scripts in their original workspace layout for reference. The large kernel images, compiled simulation inputs, foundry models and delay files are omitted. The input hashes identify the versions I used. I shortened local paths in six delay logs to filenames. The replay summary keeps the original log hashes.
