# Checking the final 50 MHz design

- [Reviewer guide](reviewer-start.md)
- [Ethernet and Linux retries](receive-retry.md)
- [Quick kit](current-release.md)
- [All results by origin](results.md)

## Sensor faults, live inputs and timing bounds

| Test | Result | What limits the claim |
|---|---|---|
| [11 Linux 6.12 sensor drivers](../experiments/build7/driver_matrix/) | **56 faults raised 56 alarms.** Linux returned [46 numbers and 10 errors](../results/build7/driver_matrix/report.json). All 56 following reads recovered without an alarm. | The checker knew the expected change in temperature. The tests used selected register reads in QEMU with RTL and functional gates. |
| [Live input for 30 transmit roles](../experiments/build7/live_data/) | **30/30 first submissions passed.** I assigned ten programs to each of three [coding sessions](../README.md#firmware-authors). A peer supplied one hidden byte per boot after startup. RTL and functional gates agreed on [all 60 cases](../results/build7/live_data/report.json). The grader rejected every swapped expectation against the external decodes. | The [earlier trial](../experiments/build7/census/) used prepared messages for the same roles. Only the input values were hidden here. Ten roles required rescaling the recorded times before decoding. |
| [41 intervals in 15 firmware images](../experiments/build7/certificates/) | **HX711 met its 100 ns deadline under the stated assumptions.** The [calculated limit](../results/build7/certificates/intervals.json) was 86.237 ns. The [earlier fixed-clock test](../experiments/timing-runs/#how-to-read-earlier-results) peaked at 84.944 ns. The [jitter test](../experiments/build7/under_load/) reached 84.962 ns with cell delays only inside the chip. | One extra capture cycle breaks the guarantee. The calculation covers selected operations. For SPI, 48 passing trials at a 195 ns half period still left the required 50 ns of setup unproven. |

**Did the sensor send zero, or did the driver turn an error into zero?** In the [error-code comparison](../experiments/build7/driver_matrix/#why-two-readings-are-especially-interesting), the DS1621 and LM77 drivers returned 0 °C for a missing acknowledgement when the adapter reported `ENXIO`. Changing only the error to `EREMOTEIO` gave −0.438 °C and −7.500 °C. The pin traces were identical across codes.

The table gives the results for unmodified Linux. With [two local patches](../experiments/build7/driver_matrix/#testing-the-two-fixes), both drivers reported each error. The next normal reads after cache expiry gave 28 °C and 32 °C. A [separate QEMU control](../experiments/build7/driver_matrix/#repeat-the-failure-without-a-chip-model) bypassed the chip model. Both patched drivers still returned 0 °C and −7.5 °C when the adapter supplied the corresponding bytes. [Check all 48 reads](../results/build7/driver_matrix/standalone/report.json).

## Host software, proofs and power estimates

**Look for the missing reply.** Linux sent 12 frames and received 11
replies. The second request had a bad checksum on the wire. Did it still
change the node's state? Its next reply was `37`, which came from the
previous good byte `92` XOR `A5`. Accepting the bad byte `FC` would have
produced `59`. All values are hexadecimal.

The [wire record](../results/build7/socketcan/gates/events.csv) and
[Linux console](../results/build7/socketcan/gates/guest/guest.txt) let
you check both ends. In the last exchange, the adapter rejected its copy
of a good reply. Buscraft sent the same byte again and Linux saw it once.

| Question | What I checked | Boundary |
|---|---|---|
| [Who gives way on CAN?](../experiments/build7/socketcan/) | Ten simultaneous starts at 125 kbit/s. Buscraft won five and lost five. Both sides retried their lost frames. RTL and functional gates recorded the same 1,480 pin rows. | Linux uses an emulated serial adapter. The fixture supplies send requests. A separate slow-corner replay matched all 24 frames. |
| [Does the engine implement its instructions?](../test/build7_isa_proof/) | The engine and loader proof covers one clock edge for all 65,536 words and four loader reset routes. Simulation caught 224 of 298 planted edits initially and 56 more with follow-up tests. | Sixteen changes affect loader fields only when their values are unused. Two reset differences converge after two clocks with START low. The proof uses symbolic memory responses. |
| [Can the MicroPython host load all four engines?](../experiments/build7/rp_host/) | MicroPython on an emulated Pico verified 210 programmed and 1,838 empty slots. The checker flagged the stale HX711 value in frame 4. Frame 5 was correct. SPI and UART ran during the alarm. | GPIO exchanges matched on RTL and functional gates. The simulator pauses between host requests. |
| [Can I change the program?](../demo/playground/) | Open `demo/playground/index.html` locally and click **Flip bit 7**. Engine 0 raises an alarm and engine 1 stores the changed byte. Edit the code or try the other four examples. | This is an executable teaching model with synthetic inputs. The tests compare it to the production encoder and Python interpreter. |
| [What does the activity cost?](../experiments/build7/power/) | I modeled four windows at three corners. Typical estimates ranged from 11.80 to 12.65 mW. Removing activity gave a plausible 12.57 mW but failed the coverage check. | Each window lasts 12.8 µs. The estimates use functional activity and extracted interconnect. They exclude delay-induced glitches and do not bound peak power. |
| [Can Linux enumerate a low-speed USB device?](../experiments/build7/usb_device/) | Linux selected configuration 1 on RTL, functional gates and slow-corner gates. A separate simulated host withheld an ACK and received the same descriptor packet again. | Five of six control transfers passed through USB/IP. The adapter mirrored `SET_ADDRESS` from usbmon. The test covers endpoint zero with precomputed replies. |
| [Do the blocks agree with the reference when connected?](../test/build7_whole/) | For one edge, 22 solver checks found no mismatch across 3,044 state bits and the wiring. All 32 planted faults produced counterexamples. | The checks use two-state logic with matching arbitrary memory responses. SRAM internals, timing and progress over multiple clocks are outside the proof. |

## Check it offline

In the extracted [quick kit](current-release.md), run `python3 -B verify.py`
and open `Buscraft-playground.html` in your browser. Run the commands below
from the root of the [tagged checkout](current-release.md#check-the-tagged-checkout) with Python 3.11+ and Node.js.
The first checks SocketCAN,
the engine and loader proof, the emulated Pico, the lab and the power estimates.
The next two check the USB captures and the saved whole-chip proof.
The remaining commands check the live inputs, sensor readings and timing
bounds. The standalone check reads saved logs without booting QEMU.

~~~sh
python3 -B tools/check_build7_experiments.py
python3 -B -m experiments.build7.usb_device.check
python3 -B test/build7_whole/run.py
python3 -B -m experiments.build7.live_data.verify
python3 -B -m experiments.build7.driver_matrix.verify
python3 -B -m experiments.build7.driver_matrix.repair
python3 -B -m experiments.build7.driver_matrix.standalone
python3 -B -m experiments.build7.certificates.verify
~~~

Add `--skip-lab` to the first command if Node.js is unavailable. That option explicitly skips
the browser model tests. The other checks decode the saved observations,
reconcile the reports and check their source bindings. The live trial uses
saved decoder output by default. Its [recheck instructions](../experiments/build7/live_data/#recheck)
cover fresh decoding and signature verification. Each study above
has separate instructions for fresh runs with its own tools and inputs.

The first five studies in the host software table started from submission revision
`c1f69f7729c74150a8be757c8ad8abf700e753ef`. All
[18 qualification inputs](../experiments/build7/qualification-inputs.sha256)
are unchanged. The CAN and Pico tests use the existing 50 MHz, four-engine
design. All observations are from simulation, formal analysis or modeling.
There are no board or silicon measurements in these experiments.
