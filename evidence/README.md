# The first read after reconnecting

I set the simulated DS1621 to 28 °C and disconnected both I²C wires for one refresh. Linux reported 0 °C. I reconnected the wires and read again. Still zero. Had the sensor even been asked?

[Linux recordings](../demo/linux-evidence.zip?raw=true) | [Four replies](#four-replies) | [Twelve programs](#twelve-programs) | [Check all three archives](#check-the-recordings)

## Reconnecting the sensor

These two lines are from the third read in `linux/runs/gates-disconnect-ds1621-stock/linux-console.log`. In `PIN_RANGE`, 3 is the read number. The next two numbers are the GPIO call counts before and after it.

~~~text
PIN_RANGE 3 1671 1671
PIN_READ ds1621 3 0
~~~

The count didn't move. The driver had cached the error code and converted it to 0 °C again. Nine seconds later the next read did reach the sensor. I changed the driver to check the read status before updating its cache and repeated the experiment.

| Linux 7.3.8 | Before | Wires open | First read after reconnecting | GPIO calls on that read | Nine seconds later |
|---|---:|---:|---:|---:|---:|
| DS1621 | 28 °C | 0 °C | 0 °C | 0 | 28 °C |
| DS1621 with local change | 28 °C | `ENXIO` | 28 °C | 743 | 28 °C |
| LM77 | 32 °C | 0 °C | 0 °C | 0 | 32 °C |
| LM77 with local change | 32 °C | `ENXIO` | 32 °C | 1,170 | 32 °C |

[Download the Linux recordings](../demo/linux-evidence.zip?raw=true), extract the ZIP and open `linux-evidence/demo/index.html`. Select **Reconnect**, then **Local patch**. Try **Genuine 0 °C** and look for the two `00` bytes. The links under the waveform lead to the guest console, pins and firmware.

Linux ran in ARM64 QEMU. Its `i2c-gpio` controller drove the simulated wires. The stock DS1621 and LM77 drivers made 16 and 24 unanswered address attempts respectively. Both the sensor and its checker were on the far side of the break, so the checker saw none of them. I issued the retry as soon as the previous call returned. The nine seconds are guest time.

## One missing ACK

For [DS1621 reads 6 and 8 in the paper](../docs/reviewer-start.md#two-drivers-reported-a-temperature-the-sensor-never-sent) I used Linux 6.12 and a virtual adapter. I went back to that setup with 27 drivers I picked for Linux 7.3.8. This time the wires stayed connected. One engine left SDA high on the read-address acknowledgment clock of one measurement. A second saw the missed reply and raised the alarm. The adapter chose which error Linux saw.

**21 drivers returned the error. Six returned numbers.** I booted those six again with a different error code. The pin recordings for each driver stayed the same.

| Stock driver | `EREMOTEIO` (−121) | `ENXIO` (−6) |
|---|---:|---:|
| LM63, ADM1025, LM95241 | −121 °C | −6 °C |
| DS1621 | −0.438 °C | 0 °C |
| LM77 | −7.5 °C | 0 °C |
| AD7414 | 28 °C | 28 °C |

Open `linux-evidence/demo/drivers.html`. Switch between the two errors for LM63, then try AD7414. The AD7414 kept the last good reading. The sample includes the two drivers I already knew about.

With local changes each of the six returned the selected error on the failed read. I compared two error codes on two chip models for each driver. All 24 failed reads changed and the other 240 paired reads agreed. These are experimental changes. The [Linux archive](../demo/linux-evidence.zip?raw=true) includes all six driver sources and diffs, the guest logs and the adapter code.

[Could the second engine tell which driver I was running?](../experiments/which-driver/) The next register gave away two fixes. The other four left the simulated wires unchanged.

I [tried mainline Linux](../experiments/linux-mainline/) with these six and the two from the [draw of twelve](../experiments/twelve-drivers/). All eight readings held up. The DS1621 did make a fresh request when I waited a second after reconnecting it.

## Four replies

I took four programs from the [eight-role draw](../docs/receive-eight-replay.md) and timed the requests so the replies overlapped. At 45.098370 ms the Microwire device drove its dummy zero. SWD released its pin 219 clocks later. The 1-Wire and DALI outputs were low the whole time.

![Device outputs during the 4.38 µs overlap. Dashes mark released pins.](overlap.png)

I changed one request at a time. I cut a Microwire write short, flipped SWD request parity, reset 1-Wire during a write and sent a DALI query to another address. In each run I compared all three other buses against the good run for 112 ms. All 12 comparisons matched edge for edge on each model. Shifting one DALI edge by 20 ns in a copy left the byte at `2A` but failed the comparison.

[Download the four-device recordings](quad-evidence.zip?raw=true). In `quad/runs/gates-healthy/pins.csv` look for `oe` equal to `e8`. That is when Buscraft drove pins 3, 5, 6 and 7 together. All five gate recordings matched RTL byte for byte. The complete four-way test used zero delay. The shorter runs with propagation delays cover three overlapping replies and only the start of the DALI exchange.

For fresh simulations, follow `quad/README.md` in the ZIP. Set `--repo` to a full clone of this repository with the [trial history](../docs/receive-eight-replay.md) and `--physical` to [`Buscraft-physical.zip`](../docs/current-release.md#get-the-review-package). The runner reads commits `0bb9f21` and `0412b55` directly.

## Twelve programs

I gave the [AI tools](../README.md#firmware-authors) three groups of four assignments. Each program ran alone on one engine. After hand-in I drew two sets of test inputs per program locally. The 12 programs used 14 to 290 instruction words. All 24 pairs of RTL and gate recordings matched. I chose the tasks. Several share a bus. Each program implements part of a device. The earlier [7 of 8 score and DALI timeout](../docs/receive-eight-replay.md) stand.

[Download the programs and recordings](stateful-evidence.zip?raw=true). In `stateful-evidence/draw/fram-1/expected.json` follow address 3. I enabled writes, read address 0 and wrote `E8` to address 3. The next write tried to put `17` there. I still read `E8`. The first write had cleared the enable bit. The 138-word program emulates four bytes of FRAM.

## Check the recordings

From the root of this checkout, with Python 3.11 or later, run

~~~sh
python3 -B evidence/verify.py
~~~

The [checker](verify.py) checks each ZIP's SHA-256, extracts it in a temporary directory and runs the enclosed verifier. To check just one ZIP, extract it and run `python3 -B verify.py` beside its README. The checks use the standard library. The lines about rejected changes are tests of the checkers.

The two Linux tests cover 114 recorded boots and 1,090 sysfs reads, counting both chip models and the local changes. The checkers rebuild firmware, decode saved pins and check the observations. They don't boot Linux or run a new simulation. All three experiments used the [same 50 MHz design](../docs/current-hardware.md). The gate comparisons above used the routed netlist without propagation delays. I have no board or silicon measurements.
