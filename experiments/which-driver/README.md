# Could Buscraft tell which driver I was running?

I took the [six Linux drivers that returned a number after a failed read](../../evidence/README.md#one-missing-ack). I knew what my changes did to the number. Could I see the fix from the sensor's end of the bus?

For each pair of runs I used the driver from Linux 7.3.8 and a copy with my local change. I didn't tell either engine which one was running. The [sensor on engine 0](target.py) counted the temperature reads. On the eighth it left SDA high when it should have acknowledged the read address. No temperature bytes followed.

The [second engine](judge.py) had just SDA and SCL to go on. I gave it rules from earlier recordings. Here is what it saw at address `48`. The registers are in hex.

| Driver | Register I refused | What Linux asked for next | What my version asked for next |
|---|---|---|---|
| DS1621 | AA | A2, then A1 | AC on read 9 |
| LM77 | 00 | 03, 04, 05, 02, then 00 | 00 on read 9 |
| AD7414 | 00 | 02 | 02 |

The DS1621 and LM77 drivers went on reading other registers after the error. My versions stopped. **The next register gave them away.** With my change, the checker had to wait until Linux started the ninth reading to find out.

On the AD7414, Linux gave me the last good reading, 28 °C. My version gave me error 121. Every edge on both simulated wires matched, right through read 11. The same thing happened with ADM1025, LM63 and LM95241, except that the stock drivers reported −121 °C. The checker left all four undecided.

## Five wrong answers

I tried the checker alone on [27 recordings of unmodified drivers](../which-sensor/). I removed the two test signals that marked measurements and command boundaries. **It called five more drivers patched.** LM73, LM75, LM92, TMP103 and TMP108 all asked for 00 again after a failed read of 00, just like my LM77. Only seven of the 21 extra drivers had an address and a refused register the rule could match.

I had thrown away a clue. Before those two requests for 00, the LM77 had asked for 02. The [revised checker](revised.py) keeps the last register other than 00 or AA at address 48 in its own word register. It requires 02 for LM77 and AC for DS1621. On the same 27 recordings it called DS1621 and LM77 stock and left the other 25 undecided. I used these recordings to choose the rule. I haven't tried it on an independent set of drivers.

## Check the recordings

From the repository root with Python 3.11 or later, run

~~~sh
python3 -B experiments/which-driver/check.py
~~~

The [checker](check.py) uses the standard library. It rebuilds the firmware, decodes the pins, compares the bus requests and replies with the adapter log, and checks all 11 Linux results in each boot. It compares both builds through the refusal and checks the exact edges after the skipped requests. It also reconstructs the input wires for both 27-driver replays from the earlier archive.

To [run ten cases again in RTL](replay.py) with Icarus Verilog (I used 14), run

~~~sh
python3 -B experiments/which-driver/check.py --rtl --jobs 4
~~~

This feeds only the recorded controller requests to the [pin bench](bench.sv). The engines must reproduce the replies, verdicts and every pin timestamp over 519 exchanges. This replay does not boot Linux.

| Live QEMU runs | Model | Boots | Correct calls | Undecided after fault | No fault |
|---|---|---:|---:|---:|---:|
| [First checker](study.csv), error 121 | RTL and functional gates | 24 | 8 | 16 | 0 |
| First checker, error 6 | RTL | 12 | 4 | 8 | 0 |
| All reads acknowledged | RTL | 12 | 0 | 0 | 12 |
| [Revised checker](followup.csv), error 121 | RTL for six drivers, gates for DS1621 and LM77 | 16 | 8 | 8 | 0 |

There were no wrong calls in the live runs with these six drivers. The first 48 boots produced 14 distinct two-wire traces. The definite calls cover four command sequences, two drivers with two versions each. I saw those same sequences on both chip models, with both adapter errors and with the revised observer.

## What the wires leave out

The Linux guests made real driver calls in QEMU. A virtual adapter turned each request into simulated I²C traffic and passed the answer back. Linux waited at least 8.1 guest seconds between reads to let the cache expire. This is separate from the immediate retry after [reconnecting the wires](../../evidence/README.md#reconnecting-the-sensor). The bridge omitted idle time between requests. Real hardware might expose timing differences.

One 131-word sensor program served all six workloads. A one-word change at instruction 68 removed the fault for the clean runs. The first observer used 115 words and the revision used 137. Neither read shared SRAM. On pins 5 and 4, 00 means no fault, 11 means undecided, 01 means stock and 10 means patched. A definite decision came during the acknowledgement of the next register byte. The observer stops looking after that command.

## Inside the [archive](recordings.tar.xz)

- Look up a case ID in either CSV. Under `study/cases/` or `followup/cases/`, open `guest/linux-console.log` for read 8, `pins/exchanges.jsonl` for the request after the missing reply, and `pins/pins.csv` for the wires and verdict. Each case also includes the uploaded hex files and final vote.
- `trial/` and `history/` hold the respective plans, source snapshots, input hashes and launchers. `extra/` holds the replay bench, both sets of 27 input histories and their output transitions. The [Linux archive](../../evidence/linux-evidence.zip) contains the earlier driver sources and patches. Kernel images, compiled simulators and the physical kit are omitted.
- The launcher knew the build. I saved the rules and firmware before drawing the case IDs. I wrote the first scoring script after that draw. The stock replay prompted the revision while the longest initial gate runs were still going. I kept the two sets of results separate. The local hashes check file contents and cannot establish the order of events independently.
