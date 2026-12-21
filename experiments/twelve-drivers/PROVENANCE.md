# How to check one reading

Take the third transfer in `cases/max6697/rtl-challenge/` in [recordings.zip](recordings.zip).
It’s the second temperature sample. The first transfer was a configuration read.

* [The profile](first/max6697/entry.json) says register `07` should return `14` for 20 °C and `1a` for 26 °C. This time the checker expects `1a`.
* In `pins.csv`, count the pulses on bit 2 of `host`. On pulse two, follow bits 0 and 1 of `pads` for SDA and SCL. The sensor repeats `14`. Bit 5 goes high at 338,030 ns and stays high until the next pulse.
* In `exchanges.jsonl`, look for `"seq": 3`. The adapter got `14` with the alarm high. In `linux-console.log`, look for `MATRIX_SAMPLE 2`. Linux returned `20000` with zero errno.
* Change `rtl-challenge` to `rtl-clean` and the same request returns `1a`. The alarm stays low. Both readings appear in [samples.csv](samples.csv).

The pin times start at capture after the programs have loaded. The milliseconds in the console come from the guest clock. [The verifier](verify.py) uses the sample pulses to line up the readings. It checks the bytes and ACKs against the adapter log, then compares the two models without comparing their guest clocks.

## What I saved

I kept the [draw rules](freeze/rules.md), [author brief](authors/brief.md) and the [first profiles and programs](first/) as they were. The [hand-in log](locks.log) records each submission. The corresponding `locked.utc` records when I finished assembling it. Compare those times to the [boot log](boots.log) and the `run.json` in each case. I started testing the early entries while the later ones were still coming in.

The first twelve attempts are under `infrastructure/isa-probe/` in the zip. Each has an idle pin record, an empty adapter log and a panic in `dme1737_isa_detect`. The 48 scored boots are under `cases/`. Four ended after setup when the guest couldn't find the requested input. Those four have no final `vote.txt`.

## Reading the hashes

[records.py](records.py) checks the archive against the original `evidence.sha256` inside it. That list covers the original working directory. It includes hashes for files omitted here, including Linux sources, binaries and duplicate uploads. For each upload the verifier compares the recorded target and checker hashes with the files under `first/`. It also rebuilds those files from the profile.

The [hardware list](hardware.sha256) uses the original paths. The host scripts are in `infra/` in the zip. The bench is [here](bench.sv), and the guest inputs have moved from `kernels/` to [linux/](linux/). For omitted models and guest binaries the verifier compares the [model hashes](../build7/blind/freeze.json) and [guest build hashes](linux/artifacts.sha256). It skips the compiled simulators.

The [beacon](beacon.json) and its [mirror](mirror.json) give the same draw. The offline check uses the saved signature bytes as the seed input. It doesn't authenticate the beacon or independently date my files.
