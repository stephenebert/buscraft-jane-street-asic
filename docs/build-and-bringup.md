# Build and test Buscraft

Use Python 3.11 or newer and Icarus Verilog with SystemVerilog support. Start in a fresh checkout. Select a different output directory to repeat a recording.

~~~sh
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short
python3 -B examples/build7/decode.py --counter-only build/short
python3 -B -m examples.build7.bridge.run --out build/bridge
python3 -B -m examples.build7.buses.run --schedule all --out build/buses
python3 -B demo/ps2-quickstart/run.py --byte 0xA5
python3 -B demo/ps2-quickstart/run.py --byte 0xA5 --bad-parity
~~~

The examples cover a [live register](../examples/build7/README.md), [shared memory and a wrong-address control](../examples/build7/bridge/README.md), [six concurrent start schedules](../examples/build7/buses/README.md) and valid and invalid keyboard parity. The examples simulate RTL. The [release guide](current-release.md) points to the corresponding gate evidence.

For loader, word operations and service tests see the [hardware test commands](../experiments/build7/README.md). Install [the pinned dependencies](../test/requirements.txt) before using cocotb and pytest.

## Check the design independently

Start with the [instruction and loader reference](isa.md). The following checks use the same frozen hardware. Each directory includes its assumptions, commands, expected output and controls.

| Question | Reproduction | Needs |
|---|---|---|
| Does an instruction do what the model predicts? | [256 generated programs](../test/build7_reference/README.md) | Python and Icarus |
| Do the connected blocks agree with the reference for one clock edge? | [Whole-chip proof and 32 fault controls](../test/build7_whole/) | Python for the saved result, Yosys for a fresh proof |
| Can two engines reserve one pad, or skip a slot? | [Two inductive proofs](../test/build7_properties/README.md) | Python and Yosys |
| Can a request arrive too early? | [Original failure](../examples/build7/mailbox/README.md), [28 repair cases](../examples/build7/bridge/regression/README.md) and [routed pin recordings](../examples/build7/bridge/timed_fix/README.md) | Python and Icarus |
| Which registers determine the 100 ns response? | [24 routed timing checks](../experiments/build7/timing_audit/README.md) | Physical ZIP, Icarus and local Docker image with OpenSTA |

## Layout

The [manual workflow](../.github/workflows/gds.yaml) uses the pinned Tiny Tapeout action and LibreLane 3.1.0.dev4. Its [18 registered inputs](../experiments/build7/qualification-inputs.sha256) include the [routing repair](../experiments/build7/physical/README.md). Skipping that step yields a different build. The [fabrication guide](fabrication/README.md) identifies the earlier submission build, with its official precheck results. The [release guide](current-release.md#physical-implementation) explains how to verify the archived layout offline.

In **Actions → Tiny Tapeout Build 7 layout → Run workflow**, select **Run GDS and precheck on one runner without uploading artifacts** to check the design without storing the build on GitHub. The [setup script](../tools/prepare_build7_actions.py) checks both upstream action files by SHA-256, removes five file transfers and gives precheck a separate Python environment. Both stages use the same `tt_submission/` directory.

The [last step](../tools/check_build7_layout.py) requires all ten tests to pass, verifies the 45 qualification files and compares the netlist and GDS with the [archived run](fabrication/submission-run-48229653967.json). It clears only the GDS timestamps for that comparison. The hashes appear in the job summary. Leave the box unchecked to save the files and run precheck on a second runner.

## External signals

Release external drivers, apply reset and allow 512 active clocks for memory initialization. [Read the six identity words](info.md) for every engine before loading and reading back a program. Use the [pin instructions](../experiments/build7/README.md) and check that STOP releases the assigned wires. The [ULX3S port](../fpga/build7/README.md) has been mapped and simulated. There is no physical board result.

## Try the same firmware on the gates

Extract `Buscraft-physical.zip` and then `build7-qualification.zip` into a new directory. Set `QUAL` to the absolute path of the directory containing `receipt.json`, `models` and `final`. In the checkout, run the following.

~~~sh
export NETLIST="$QUAL/final/nl/tt_um_stephen_ebert_flex6.nl.v"
export CELLS="$QUAL/models"
python3 -B -m examples.build7.run --mhz 50 --counter-only --out build/short-gates \
  --netlist "$NETLIST" --cells "$CELLS"
python3 -B examples/build7/decode.py --counter-only build/short-gates
cmp build/short/pins.csv build/short-gates/pins.csv
~~~

The comparison uses the earlier RTL recording. This functional run can take several minutes. The [delay sweep](serial-timing.md) uses separate timing models.
