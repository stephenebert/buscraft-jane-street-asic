# EEPROM bench checklist

This is an operating plan for one person using presoldered boards. **No physical
assembly, programming or measurement has been performed.** Use the exact nets
in the [wiring guide](../peripherals/eeprom-wiring-guide.md), the current
[bring-up software](../../../demo/eeprom-bringup/README.md) and its case bundles.
The older two-channel recorder and manual serial arming instructions are not
the procedure for these bundles.
The [parts readiness update](../reviews/parts-readiness-update.md) records the current
offers, unresolved assembly/connector choices and binding of the qualified
FPGA image to the current reset implementation.
The [selected connector plan](eeprom-fixture-connectors.md) now defines the
removable arrangement and contact schedule. The separate
[v3.1.8 source review](ulx3s-v318-compatibility-review.md) supports that revision
as a purchase candidate without changing historical v3.1.7 qualification.

## 1. Before ordering

- [ ] Resolve the [purchase brief](eeprom-purchase-brief.md): ULX3S **v3.1.7 or
  source-reviewed v3.1.8,
  LFE5U-85F-6BG381C**, both J1/J2 headers already fitted, their mounting side
  and connector convention, and intended 3.3 V J1 banks. Record the actual
  revision and applicable source review. A loose-header offer still requires
  an assembly decision. Seller confirmation still needs arrival checks.
- [ ] Choose three non-wireless RP2040 **Pico H** boards, four micro-USB data
  cables/usable powered ports, a multimeter and the guide's wiring materials.
  Identify the exact mating connectors before choosing wire genders.
- [ ] Resolve a **solder-free, removable isolation arrangement** for every
  board's signals, not just the FPGA connector. It must be keyed or otherwise
  mechanically constrained against reversal and one-pin offsets, accessible
  to one person, and operable without moving individual live jumper wires.
  A loose collection of Dupont leads does not establish this requirement.
- [ ] Keep common ground separately connected during signal isolation. Place
  the **10 kΩ reset pull-down on the FPGA side** of its disconnect, so it
  remains connected between FPGA reset_n and ground when the host is removed.
  Include the host's 3V3 pull-up feed in the isolation plan.

The selected D-sub/terminal-carrier arrangement now has exact parts and a
logical contact map. Actual fit has not been inspected. The FPGA-side adapter
and cable branch depend on the seller's fitted headers; the software and
logical netlist do not prove a ready-to-connect kit.

## 2. Assemble and inspect with every USB cable unplugged

- [ ] Photograph the actual board revision, FPGA marking and fitted header
  faces. Mark **one** applicable ULX3S numbering column on the wiring matrix;
  do not infer pin 1 from a cable stripe or an unrelated board photograph.
- [ ] Label HOST, CONTROLLER and RECORDER, their cables, connectors and ports.
  Fix the boards on a nonconductive surface with accessible disconnects.
- [ ] Assemble the harness off the boards. Check every endpoint, adjacent-pin
  isolation, resistor values and common ground by continuity/resistance.
  Check the removable arrangement itself in both connected and isolated states.
- [ ] Verify two 4.7 kΩ bus pull-ups to **host physical pin 36 only** and the
  FPGA-side 10 kΩ reset pull-down. No regulator outputs are joined; Pico
  VSYS/VBUS, RUN and the ULX3S 5 V header contacts are not harness connections.
- [ ] Confirm host GP28 is the permanent probe **input** and recorder GP0–7
  are the eight specified input taps. Pico GPIO numbers are not physical pin
  numbers and are not interchangeable with ULX3S GP/GN net names.
- [ ] Leave **all interboard signal paths isolated** for initial power and
  programming. Retain the separate common ground and local reset resistor.

Any changed wire requires this unpowered inspection again. A connector's
preassembled mating operation is distinct from changing its internal wiring.

## 3. Power and program while signals remain isolated

- [ ] Power each Pico through its own USB input and the FPGA through **US1**
  (FT231X/JTAG). Measure each local 3.3 V rail and the actual J1 bank supply.
  Never use resistance/continuity mode on powered circuitry.
- [ ] Load the matching, hash-checked UF2 files onto the labeled Picos while
  their signal paths remain isolated. Initially use HOST-CALIBRATION-probe,
  the selected case's controller and RECORDER-measurement. Fill in actual
  observations in the bundle's flash receipt; an unfilled template is not proof.
- [ ] Use the saved reset-qualified FPGA image
  `build/reset-fpga-qualification-02/fpga-build/candidate-eeprom-ulx3s.bit`.
  Its SHA-256 must be
  `5b9a7c0b214b76488caf51b83e3eed25ac502a87d63c6cea92a672256bb163f4`.
  Check it against the
  qualification report (`build/reset-fpga-qualification-02/report.json`, not included),
  SHA-256 `fd3b61d75274e3aee107c74b18c0d862ac2b248832e8e7ab8667b5867e58e35c`,
  bound by the [tracked qualification record](../../../results/reset_qualification.json).
  Preserve the older images/results as historical evidence. Record the actual
  image hash separately from the Pico case manifest, together with the
  programming command, tool version, complete output and success/failure.
  The reviewed volatile command, executed from the repository root, is:

  ```sh
  build/tools/oss-cad-suite/bin/openFPGALoader -b ulx3s -m build/reset-fpga-qualification-02/fpga-build/candidate-eeprom-ulx3s.bit
  ```

  `-m` selects SRAM in the pinned loader; do not add `-f` or substitute
  `ulx3s_dfu`/`ulx3s_esp`. US2 is not this programming connection. See the
  [source-grounded loading instructions](../../../fpga/ulx3s/README.md#later-volatile-programming-and-first-power-up).
  A successful command records a load attempt/result, not independent
  attestation of every running circuit or a physical timing check.
- [ ] With the intended images idle and **all four boards powered**, check
  reset_n low before closing the inspected signal connectors. Keep ground
  connected throughout. Confirm held-reset ACK/status low and SDA/SCL idle high.
  The clock probe is masked low in reset; its running frequency is checked
  during calibration, not while reset remains asserted.

Stock FPGA flash may drive arbitrary selected pins. Our reset_n input does not
control an unrelated stock image. Every FPGA power cycle loses this SRAM image:
isolate signals and repeat the load before reconnecting.

Our procedure also isolates signals between Picos. The
[Pico datasheet §4.2](https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf)
identifies a reverse-diode path on ADC-capable GP26–29, including the host's
SDA/SCL/probe inputs; it distinguishes ordinary GP0–25 used by the controller
and recorder. The earlier statement that host pull-ups necessarily backfeed
those controller/recorder pins was too broad. Keep all-board isolation as this
fixture's conservative operating procedure. Do not remove a board's USB power
while its signal paths remain connected or assume a hub powers boards simultaneously.

## 4. Calibrate, then replace the host image

- [ ] Close other serial terminals. Let the collector own the named port and
  issue its identity query; do not consume the one-shot startup exchange by
  manually sending `?` or `a` first.
- [ ] Run the README's `--probe-port` acquisition into a fresh directory.
  Check the host-probe export and relative clock measurement. This image keeps
  command/request/trigger low, briefly releases reset for its 1.6 ms capture,
  then reasserts it. It does not start the ASIC program.
- [ ] Retain the trial host's 10 µs reset assertion and 5 µs post-release wait,
  followed by its 1 µs bundled-data setup. With stable PLL lock, wrapper
  readiness takes three core edges and the current ASIC's reset release takes
  two more. The digital first probe rising edge is at edge thirteen; physical
  calibration must confirm a running clock before trial firmware is used.
  These waits do not independently prove physical PLL lock.
- [ ] Before reflashing the host, isolate its signals **and pull-up supply**
  from the other boards. The FPGA-side reset resistor must stay connected.
  Use the exact selected case's HOST image, record its hash and observation,
  restore power, then reconnect only after the same idle checks.
- [ ] Record the actual host USB path after re-enumeration. The evaluator
  requires the trial's host port to match the probe record. If it changes,
  resolve device identity and the calibration procedure before proceeding;
  do not alter a saved acquisition to make the paths agree.

Calibration is relative to the FPGA probe, not an externally calibrated second.
It does not measure analog bus rise time or prove worst-case service latency.

## 5. Run one case; preserve its evidence

- [ ] Start with the labeled, matching bundle and fresh one-shot Pico sessions.
  This harness has no RUN reset wiring: plan an **isolated USB power-cycle**
  when a Pico needs rebooting. BOOTSEL is not a general reset button. Keep the
  FPGA powered, or repeat its isolated SRAM loading if its power was removed.
- [ ] Check reset/idle levels again. Use the explicit host/controller/recorder
  paths and a new output directory. The collector queries all roles, then arms
  **recorder → controller → host**. Never send duplicate arms or retry in place.
- [ ] Allow bounded acquisition to finish without unplugging, reflashing or
  touching signals. The `stopped_host` control is its declared firmware stall;
  simulate neither that fault nor `stale_choice` by pulling a power cable.
- [ ] Save the raw streams, acquisition report, measurement, artifact manifest,
  filled operator receipt, FPGA load log and host calibration. Evaluate the
  trial using the README's command. DONE means finished, including failures;
  `collected` alone is not acceptance.
- [ ] After a reviewed first case, execute the seven declared cases and repeat
  each ten times in separate directories. Expected negative-control outcomes
  must match their case criteria. Keep every failed attempt and stop acceptance
  on an unexplained mismatch; do not discard failures to obtain ten passes.

## 6. Shut down or prepare another case

- [ ] Wait for records or the collector's bounded failure, and close the serial
  session. Confirm the intended host has returned reset/trigger low; do not
  assume a missing result means it has done so.
- [ ] With boards still powered and common ground present, open the reviewed
  preassembled signal isolation arrangement, including the pull-up feed where
  needed. Do not rearrange exposed live jumpers. Only after all cross-board
  paths are isolated, remove individual USB supplies; remove ground last.
- [ ] For a new case, reflash/reboot the required Picos while isolated, record
  their identities, and repeat the applicable startup checks. Changes to
  actual wiring require all power removed and a new continuity inspection.

## Stop conditions and remaining observations

Stop before connection for an unknown revision/orientation, unsoldered headers,
unresolved isolation mechanics, wrong bank voltage, continuity fault or failed
SRAM load. Stop a trial's acceptance for wrong firmware identity, missing clock,
unexpected reset/ACK/DONE behavior, corrupt/incomplete records or unexplained
timing disagreement. Do not investigate by moving wires on a powered assembly.

Actual connector mating clearance, secure contacts, USB enumeration, supply
sequencing, levels, reset behavior, I2C rise time and timing margins remain
unmeasured. The current digital captures cannot certify all analog behavior.
If the isolation arrangement cannot be operated safely by one person, remain
at isolated board tests until the mechanical design is resolved. This checklist
adds operational placement/sequencing requirements; it changes no FPGA pin map,
Pico role, firmware, existing evidence or claimed physical result.
