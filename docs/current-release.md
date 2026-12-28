# Verify Buscraft

## Get the review package

On `main`, [check all three archives](../evidence/README.md#check-the-recordings) from a checkout or download [linux-evidence.zip](../demo/linux-evidence.zip?raw=true) to see the [first read after reconnection](../evidence/README.md#reconnecting-the-sensor). The earlier review tag predates these tests.

For the tagged review package, look for `Buscraft-quick-review.zip` under **Assets** in [this repository’s releases](https://github.com/stephenebert/buscraft-jane-street-asic/releases). Extract it, open `Buscraft-playground.html` in a browser and click **Flip bit 7** to see the alarm. If a link in an older README takes you to a missing page, use the [links for the archived kits](#links-for-the-archived-kits).

To [check the saved recordings](#check-the-application-recordings), download `SHA256SUMS.txt` alongside the ZIP. The release has seven base files and five optional supplements. To [check the seven base files](#check-all-seven-downloads), use the [review tag](https://github.com/stephenebert/buscraft-jane-street-asic/tree/buscraft-review-50mhz-r2) and the assets in the table below. `SHA256SUMS.txt` lists the six other base files.

| Release asset | What to do |
|---|---|
| `Buscraft-quick-review.zip` | Run the five examples in the browser. To check the [Linux readings](reviewer-start.md#two-drivers-reported-a-temperature-the-sensor-never-sent) and [HX711 replay](reviewer-start.md#one-minute-hx711-replay), run `python3 -B verify.py` after extraction. |
| `Buscraft-receive-retry.zip` | Extract separately and run `python3 -B verify.py` with Python 3.11 or later. [Check Ethernet reception and Linux retries](receive-retry.md) or inspect the [Ethernet](../experiments/build7/ethernet_rx/) and [Linux](../experiments/build7/linux_retry/) sources. |
| `Buscraft-build7-under-load.zip` | Extract separately and run `python3 -B verify.py` for the [four-engine test, shared block and HX711 timing](../experiments/build7/under_load/README.md). The [same ZIP](../results/build7/under_load/Buscraft-build7-under-load.zip) is in the checkout. |
| `Buscraft-physical.zip` | Extract separately and run `python3 -B verify.py`. Add your checkout path to compare all 18 inputs, including the [description update](submission-provenance.md). |
| `Buscraft-equivalence.zip` | Run `python3 -B equivalence/check.py` from its extraction directory. Add `--rerun` with the documented OSS CAD Suite to repeat the EQY and ABC RTL-to-gate equivalence checks. |
| `Build7-release.json` and `SHA256SUMS.txt` | Match the seven downloads against the tagged checkout. |

For the earlier Linux controller test at an unused I²C address, download `Buscraft-linux-pin-evidence.zip` from the same release. Its [offline check](linux-pin-evidence.md) decodes the pins and compares them with the result Linux reported.

For the one-button gamepad, download `Buscraft-usb-gamepad.zip` from the same release. The [gamepad replay instructions](usb-gamepad.md) give the archive checksum and commands to compare the retried USB packet with the button events in Linux. The separate [USB retry proof](reviewer-start.md#usb-retry-proof) uses `Buscraft-USB-retry-proof.zip` to check what happens if the button changes before the retry.

Two more downloads let you inspect the design history. Use the [historical replay guide](historical-replays.md) with `Buscraft-historical-replays.zip`, or [compare the hosted layout](submission-provenance.md#verify-the-hosted-layout) with `Buscraft-hosted-layout.zip` and `Buscraft-physical.zip`.

## Check the application recordings

Download `Buscraft-quick-review.zip` and `SHA256SUMS.txt` into the same directory. From there, check the ZIP and replay the recordings with Python 3.11 or later. The verifier uses only the standard library.

~~~sh
grep '  Buscraft-quick-review[.]zip$' SHA256SUMS.txt | shasum -a 256 -c -
unzip Buscraft-quick-review.zip -d buscraft-review
cd buscraft-review
python3 -B verify.py
~~~

The kit checks the [original and patched Linux drivers](../experiments/build7/driver_matrix/#testing-the-two-fixes) and the [separate QEMU control](../experiments/build7/driver_matrix/#repeat-the-failure-without-a-chip-model). It reads saved logs. The driver guide explains how to boot the guests again.

The kit regrades the [60 live-input recordings](../experiments/build7/live_data/), repeats the 7,680-input model check and recomputes [41 conditional timing intervals](../experiments/build7/certificates/). The offline run uses saved annotations and identifies skipped decoder and signature checks. The live-input guide explains how to run those checks from the checkout.

For the [host experiments and design checks](build7-experiments.md), the verifier checks the SocketCAN, emulated Pico and Linux USB recordings, the saved engine and loader proof, the whole-chip proof, the power estimates and the offline lab file. It does not rerun the simulators or solvers. To compare the lab against the production encoder and the Python model, run `python3 -B demo/playground/verify.py` with Node.js installed.

The quick kit also checks [all four SPI modes](controllers.md#all-four-spi-modes), the [USB transmitter, prepared Ethernet and the PIO comparison](../experiments/build7/packets/). It reads the pin recordings and saved decoder reports offline. The individual guides explain how to rerun the simulators and external decoders.

For the [four-engine word test](../results/build7/words/), the kit compares every host exchange and pin sample recorded in the RTL and gate simulations. It also decodes the [MDIO, TM1637 and SENT recordings](../experiments/build7/blind/README.md) and repeats the altered-recording checks.

The [30-role study](../experiments/build7/census/README.md) reassembles the images, compares RTL and gate recordings and checks saved outside annotations against both the intended and swapped values. The offline verifier prints `SKIP` for each PXX1 decoder it did not run. It still checks the recorded pins and compares the two saved reports. [Rerun the external decoders](../experiments/build7/census/README.md#reproduce) to compare fresh output with those records.

## Check the tagged checkout

The registered studies check the exact assembler source used in the original runs. On `main`, the assembler also lets you correct a rejected batch and retry it safely. For the original experiments, open a terminal outside your working copy and get the tested version once.

~~~sh
git clone --branch buscraft-review-50mhz-r2 https://github.com/stephenebert/buscraft-jane-street-asic.git buscraft-source-r2
cd buscraft-source-r2
~~~

If a replay on `main` stops with `ValueError: protocol_program.py`, the registered assembler hash differs. Run that command in the tagged clone above. To confirm you are there, `git rev-parse HEAD` should print `6aab3762c7d17232af6811847586acd8e22bee58`.

From that directory, use Python 3.11 or later to check the [live-request draw](../experiments/build7/reactive/), [controllers and duplex UART](controllers.md), [CAN arbitration](../experiments/build7/can_arbitration/) and [separate CAN pins](../experiments/build7/can_transceiver/).

~~~sh
python3 -B -m experiments.build7.reactive.run
python3 -B -m experiments.build7.reactive.supplement
python3 -B -m experiments.build7.spi_uart.check
python3 -B -m experiments.build7.spi_modes.check
python3 -B -m experiments.build7.spi_modes.delays
python3 -B -m experiments.build7.i2c_controller.check
python3 -B -m experiments.build7.i2c_fast.check
python3 -B -m experiments.build7.i2c_fast.delays
python3 -B -m experiments.build7.controller_decode
python3 -B -m experiments.build7.can_arbitration.check
python3 -B -m experiments.build7.can_transceiver.check
python3 -B -m experiments.build7.usb_device.check
python3 -B test/build7_whole/run.py
~~~

Run `python3 -B -m experiments.build7.reactive.commits` to check both registrations against the evidence included in this checkout. The [trial guide](../experiments/build7/reactive/#what-was-fixed-when) explains what was fixed at each registration.

To run fresh external decodes, add `--decode` to the SPI modes or USB device `.check` command with the [sigrok image](../experiments/build7/census/external/) installed. To repeat the [whole-chip proof](../test/build7_whole/) with Yosys, run `python3 -B test/build7_whole/run.py --out build/fresh-whole-check` in the checkout.

## Check all seven downloads

With all seven files in a fresh directory, run `shasum -a 256 -c SHA256SUMS.txt` there to check the six files listed in the checksum file.

Use the [tagged checkout](#check-the-tagged-checkout) above for the seven-file verifier.

From that checkout, run `python3 -B tools/verify_build7_release.py PATH-TO-DOWNLOADS` with the path to the directory containing the seven files. The verifier checks that the release record names the checked-out commit and checks both registrations against the preserved records. It replays the live-request draw and supplemental probes, compares the Ethernet sources and generated Linux guests with the receive-and-retry archive, then checks the registered inputs and layout. To generate new pin recordings see [Build and test](build-and-bringup.md).

The [additional checks in the checkout](build-and-bringup.md#check-the-design-independently) compare execution with a Python model, prove two control properties, exercise mailbox timing and retrace the routed HX711 path.

## Physical implementation

<a id="layout-and-timing"></a>

**All ten official Tiny Tapeout prechecks passed** in [run 49094746040](https://github.com/stephenebert/buscraft-jane-street-asic/actions/runs/49094746040) at `c878b10`. I ran [the build and precheck on one runner](build-and-bringup.md#layout). Open **GDS and CMOS5L precheck on one runner** for the results. GitHub marks the separate job for uploaded files as skipped.

The rebuild checked all 18 source inputs and 45 qualification files. Its GDS matched [run 48229653967](fabrication/submission-run-48229653967.json) after clearing the timestamps in 193 records. That earlier run used hardware revision `0412b55`. The [offline comparison](submission-provenance.md#verify-the-hosted-layout) uses its archived files and the original engineering layout.

An earlier rebuild in the submission repository also passed all ten. Its [test results](fabrication/precheck/results.xml) belong to [run `48214307554`](fabrication/run.json).

The [physical ZIP](#get-the-review-package) contains the original engineering layout from run `47674780883` of `stephenebert/buscraft`. Extract it to inspect the files below.

| File in the archive | What to check |
|---|---|
| `checks/precheck-audit.json` | `all_passed` is `true` and `passes` is `10`. The original reports are in `precheck_reports.zip`. |
| `tt_submission.zip` | Open `tt_submission/tt_um_stephen_ebert_flex6.gds` for the layout and the adjacent `.v` for the gate netlist. |
| `verify.py` | Run `python3 -B verify.py /path/to/checkout` from the extracted directory to compare all 18 inputs, including the [description change](submission-provenance.md). This checks archived evidence. |

The hosted netlist and DEF are byte-identical to the ones used locally. The GDS streams match after removing library and structure timestamps, and all three SDFs match after removing the date headers. The original files retain their own hashes.

| View | SHA-256 |
|---|---|
| Rebuilt GDS, run 49094746040 | `d7810759eafa7e83cb5c6bb233a2d62fc88678346767dddebf9e558dab2ac9b3` |
| Hosted run 48229653967 GDS | `245976bd6cd2401f7b58a225c2773a114f78ef51b3515f56862942c33a2f9d32` |
| Engineering run 47674780883 GDS | `e78b4d526c188e595c1aa1e722666aac03565aac6b23e15ba6bee7288bf782f4` |
| Local GDS | `50cc018bb295015f4d587a4e8b7ff3c941eaaea6b0fdc688ab0e8a0f4382301b` |
| Logical gate netlist | `40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a` |

| Timing model | Setup, 8 ns I/O | Setup, 10 ns I/O | Hold, both | HX711 bound, 10 ns I/O |
|---|---:|---:|---:|---:|
| Fast | +7.861 ns | +5.861 ns | +0.149 ns | 82.868 ns |
| Typical | +5.807 ns | +3.807 ns | +0.349 ns | 84.087 ns |
| Slow | +2.387 ns | +0.387 ns | +0.706 ns | 86.237 ns |

For the preceding four-engine layout, the [earlier 50 MHz screen](fabrication/timing-and-grid.md#the-earlier-50-mhz-screen) records why the instruction fetch changed.

The 20 ns clock leaves 8 ns each way in the default flow. The additional screen holds both external delays at 10 ns. The fast logic library is at −40 °C and fast SRAM at −55 °C. All views use nominal extracted RC. These HX711 tests predate the [check on an internal wire](../experiments/timing-runs/). The reader saw a peak of 84.944 ns across 3,750 fixed-clock observations. A [separate study](../experiments/build7/under_load/#where-does-the-clock-start) with clock offsets, jitter and variable input delay reached 84.962 ns within the wire budget. For that study I count only cell delays inside the chip. Propagation runs skip timing-check sections. Static checks cover setup and hold separately. At 60 MHz with 10 ns each way, setup missed by 2.946 ns. The selected design runs at 50 MHz.

The [repair](../experiments/build7/physical/README.md) is part of the build. The SRAM settings disable Magic DRC. KLayout checks geometry. The 118 abstract obstruction markers had no SRAM Metal4 drawing in their boxes. I checked 27 layer and datatype pairs against the foundry master. The polygons matched on all 22 pairs that contained them. The other five contained only labels. The [hosted power-grid reports](fabrication/timing-and-grid.md#the-submission-power-grid) show the intermediate markers, the SRAM stripe extension and the final connectivity check on both supply nets. These checks do not measure power consumption. Netgen reported a unique match with array internals black-boxed. The RTL-to-gate equivalence checks used 675 EQY partitions and 9,616 ABC comparisons with matching SRAM responses. Both checks rejected a deliberate two-bit address swap.

## Recreate the layout figure

To render the layout, place `Buscraft-physical.zip` in the repository root. Install the dependencies listed in the [plotting script](../tools/render_build7_layout.py) and run the following command there.

~~~sh
python3 tools/render_build7_layout.py Buscraft-physical.zip build7-layout.png
~~~

The script checks the hosted GDS hash, dimensions and instance counts. Blue marks standard cells and selected routing layers. Gold marks the four instruction memories and the shared data memory.

- [Verification records](../results/build7/README.md)
- [Provenance](submission-provenance.md)
- [Timing limits](serial-timing.md)

## Links for the archived kits

I kept the seven tagged downloads intact. Some of the older READMEs still point to the repository I used during development. These links open the same topics here.

| Where you started | Where to look |
|---|---|
| Quick review | [Experiments](build7-experiments.md), [controllers](controllers.md), [instruction set](isa.md), [engine and loader checks](../test/build7_isa_proof/README.md) and [pad ownership and SRAM grants](../test/build7_properties/README.md) |
| Protocol draws | [30 roles](../experiments/build7/census/), [plan](../experiments/build7/census/PLAN.md), [draw record](../experiments/build7/census/beacon.json) and [three earlier roles](../experiments/build7/blind/README.md) |
| Linux drivers | [Linux integration](../experiments/linux_integration/README.md) and [build image](../experiments/linux_integration/Dockerfile) |
| USB | [Transmitter](../experiments/build7/packets/usb/README.md), [review image](../demo/reviewer/Dockerfile) and [Linux guest image](../experiments/release_integration/Dockerfile) |
| HX711 | [Timing audit](../experiments/build7/timing_audit/README.md) and [four engines under load](../experiments/build7/under_load/README.md) |
| Physical files | [Download guide](#get-the-review-package) for `Buscraft-physical.zip` and the other eleven files |
