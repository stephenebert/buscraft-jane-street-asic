# MCP23017 first physical session

Prepared October 2, 2026. **No physical trial has taken place.** This guide
uses the existing FPGA/Pico implementation; it does not test manufactured
CMOS5L silicon. The separate [silicon plan](silicon-validation-plan.md)
defines that later milestone.

## Before ordering and connecting

Use the [parts brief](mcp23017-purchase-brief.md). Stephen is sending the
[supplier inquiry](ulx3s-supplier-question.md); the actual FPGA revision,
part and fitted headers still need confirmation. Resolve the matching ribbons,
USB data connections and delivered cost before ordering. The FPGA build targets
v3.1.7/85F; the bounded v3.1.8 source comparison does not inspect a delivered unit.

On arrival, photograph board markings and both header mating faces. Label
the three RP2040 Pico H boards HOST, CONTROLLER and RECORDER. Use only the
[MCP contact schedule](../../../hardware/mcp23017-fixture/CONTACTS.md) and
[MCP net list](../../../demo/mcp23017-bringup/wiring.json). The earlier EEPROM
GP28 assignment, recorder channels and example bitstream are different.

With everything unpowered, continuity-check the assembled fixture against
each named endpoint. Check adjacent-contact isolation, common ground, the two
4.7 kΩ and three 10 kΩ resistors, and absence of any joined regulator outputs
or connected 5 V terminals. Keep reset/policy pull-downs on the FPGA side of
its removable connector. Secure and cover unused terminals.

Keep all four signal plugs isolated during individual power-up, programming
and power changes. Record the three Pico 3.3 V rails and the ULX3S fixed and
selectable bank supplies at identified test points. J1 must use the reviewed
3.3 V configuration. Resistance/continuity measurements require power removed.
Record actual readings, instrument and applicable board limits; resolve an
unexpected reading before interconnection. The worksheet does not supply
invented voltage tolerances or certify an uninspected assembly.

## Local files and observation record

The existing fourteen case kits are in `build/mcp23017-board-kits-01/`.
Their notices and source snapshots belong with the images. A fresh integrity
audit and unfilled observation/flash records are in
`build/mcp23017-first-session-01/`; the committed
[preparation receipt](../../../results/mcp23017_first_session_preparation.json)
binds that audit. No build or firmware change was needed.

Use a new observation record and output name for every attempt, including
failed attempts. Keep original kit templates unchanged. A copied receipt is
an operator record, not proof of what is running on a board. Keep terminal
logs, photographs, raw captures and measurement files with it.

## Load the intended images with signal plugs isolated

For each Pico, use its labeled kit UF2. With only the intended Pico connected
for programming, hold BOOTSEL while attaching USB, release it, and copy the
correct UF2 to its `RPI-RP2` volume. It reboots after loading. Record its role,
file hash, physical label and observed serial-port path. This is the
[Raspberry Pi BOOTSEL workflow](https://www.raspberrypi.com/documentation/microcontrollers/c_sdk.html#your-first-binaries).
Calibration uses the separate probe image described below.

For the FPGA, use **US1**, the main FT231X/JTAG micro-USB connector. Keep the
signal plug isolated and reset held low by its board-side pull-down. Compare
the kit's `MCPFPGA.bit` SHA-256 with its `manifest.json`, then load that file
into volatile SRAM. This is a future hardware command, **not executed during
preparation**. Have only the intended ULX3S FTDI programming adapter connected;
the loader otherwise defaults to the first matching adapter. From the
repository root, for the first case:

```sh
build/tools/oss-cad-suite/bin/openFPGALoader -b ulx3s -m \
  build/mcp23017-board-kits-01/old_no_event/MCPFPGA.bit
```

Save the tool version, exact command, image hash and complete output. The
installed loader's `--help` confirms `-m` means `--write-sram`; the
[pinned loader guide](https://github.com/trabucayre/openFPGALoader/blob/85be4fa02b2dd6a83716d7dfac3d25bbd260ff7b/doc/guide/first-steps.rst)
explains volatile versus flash loading and default adapter selection.
Power cycling loses this load and can boot unrelated existing flash contents;
repeat isolated loading after every FPGA power cycle. A reset signal cannot
make an unrelated bitstream safe. Do not substitute the EEPROM example image.

## Calibrate, then restore the trial wiring

1. With all boards off and signal plugs isolated, move the single HOST
   contact-26 lead from POLICY-HARNESS to PROBE as shown in the contact
   schedule. Do not bridge the blocks. Load
   `CALIBRATION/HOST-PROBE-ISOLATED.uf2` on HOST, plus the first case's
   CONTROLLER image and MCP RECORDER image on their labeled boards. Leave
   those two roles idle; the probe collector only arms HOST.
2. Load the intended FPGA image in isolation. Establish fixed common ground
   and have every connected board powered with intended firmware idle before
   mating the secured signal plugs. Never connect to an unpowered GPIO.
3. Close other serial terminals. Replace the port below with the inspected
   HOST port and run the **probe-only** collector:

   ```sh
   .venv/bin/python demo/eeprom-bringup/collect.py \
     --probe-port /dev/cu.YOUR_HOST \
     --output build/mcp-physical-probe-01
   ```

4. Preserve its raw output and decoded clock ratio. This is relative to the
   Pico sampling clock, not an independently calibrated second. Missing or
   malformed clock evidence is a reason to investigate before a trial.
5. Isolate all signal plugs before removing power. With everything off, move
   contact 26 back to POLICY-HARNESS. Check that HOST GP28 reaches policy and
   is disconnected from PROBE. Load the trial HOST image only after restoring
   that wiring. Reload the FPGA after its power cycle, still in isolation.

GP28 is an input in calibration and an output in trials. The clock probe is
also an output. Their separation is a manual inspection requirement; this
fixture has no physical interlock. The RECORDER clock-probe input remains in
place in both modes.

## First four trials

Use the complete kit for each case; do not mix controller variants. These
expectations come from the existing [frozen cases](../../../demo/mcp23017-bringup/cases.json):

| Order | Case | Expected notifications | IRQ pending at completion | Purpose |
| --- | --- | ---: | --- | --- |
| 1 | `old_no_event` | 0 | No | No-event wiring/control smoke test |
| 2 | `old_no_dump` | 1 | No | Positive interrupt delivery control |
| 3 | `old_clear` | 0 | No | Old diagnostic read consumes the event |
| 4 | `fixed_clear` | 1 | No | Corrected diagnostic range preserves delivery |

After calibration, load `HOST-old_no_event.uf2`,
`CONTROLLER-old_no_event.uf2` and `RECORDER-mcp23017.uf2` from that kit.
With intended images idle, confirm reset_n, policy, trigger, DONE, ACK/status
and clock probe are low; SDA, SCL and IRQ are high through their pull-ups.
The clock probe is masked while reset is held. The collector does not
independently establish all these pre-arm conditions. Follow the same
isolated-load/interconnection procedure above.

**Let the collector send the first `?` query.** HOST and CONTROLLER accept a
single preparation query per boot; manually querying them in a serial terminal
first will consume it. If that happened, restart in isolation before collecting.
Identify ports by physical board labels and isolated enumeration, not by
guessing their numerical order. Close other serial terminals.

Fill the copied flash receipt with actual observations. Replace the three port
placeholders below; these commands perform hardware I/O only when run later:

```sh
.venv/bin/python demo/mcp23017-bringup/collect.py \
  --case old_no_event \
  --host-port /dev/cu.YOUR_HOST \
  --controller-port /dev/cu.YOUR_CONTROLLER \
  --recorder-port /dev/cu.YOUR_RECORDER \
  --artifact-manifest build/mcp23017-board-kits-01/old_no_event/manifest.json \
  --flash-receipt build/mcp23017-first-session-01/flash-receipts/old_no_event.json \
  --output build/mcp-physical-old-no-event-01
.venv/bin/python demo/mcp23017-bringup/evaluate_trial.py \
  --input build/mcp-physical-old-no-event-01 \
  --output build/mcp-physical-old-no-event-01-functional.json
```

The collector queries all roles, then arms RECORDER, CONTROLLER and HOST in
order. The firmware is one-shot: before another attempt, isolate signal plugs,
restart/load the intended roles, reload a power-cycled FPGA, and reconnect only
when all intended images are powered and idle. Use fresh output paths and the
matching case/kit/receipt every time. Preserve failures and diagnose them before
moving to the next case; do not change expectations to obtain a pass.

`collected` establishes complete transport records. The separate evaluator's
`passed_recorded_functional_checks` establishes its byte/effect/order checks.
Neither status establishes analog timing, MCU worst-case service time, or ASIC
operation. The first four trials are an initial demonstration, not the entire
acceptance suite. Next run all fourteen declared cases, including ordinary
fixed-model comparators, preserving-model controls and stale/stopped faults.
The fault captures intentionally cannot earn a completed-workload verdict;
review their abort/watchdog evidence against the fixed plan instead.

## Measurements still required

Record bus rise/fall times and levels, policy setup/stability, IRQ delay from
the eighth falling SCL edge, clock ratios, host service/capture age and memory
headroom. Apply source-grounded limits before making a qualification claim.
The digital 450 ns IRQ delay is a simulation expectation, not a measured board
limit. A multimeter and the nominal 10 MS/s Pico recorder cannot establish
analog rise time or precise sub-sample margins; arrange suitable instrument
access for those measurements. Their absence leaves electrical qualification
pending even if functional captures pass.

The current programmed limits are a 20 MHz FPGA core, 100 kHz I2C with 100 μs
transaction gaps, a 10 ms host budget, 13 ms controller I/O deadline, 14 ms
controller case bound and a 16 ms recorder window. These are implementation
settings, not demonstrated physical guarantees. The event is injected in the
host model; there is no physical MCP23017 or sensor in this fixture.
