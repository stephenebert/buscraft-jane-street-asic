# Recipe adaptation: common operator instructions

This is a small engineering pilot of two interfaces to the same qualification
engine. Work only in your assigned output directory. You are not being asked
to improve the chip, change task requirements, invent a verification method or
predict competition selection. The coordinator supplies your arm (`api` or
`cli`), source checkout, assigned directory, pinned runtime and frozen invocation
instructions. Both arms receive the same information and computation facilities.

## Public request and exact semantics

A recipe is a JSON/Python dictionary with exactly four integer fields:

- `address`: ordinary seven-bit device address 8 through 119 inclusive. It does
  not include the R/W bit.
- `pointer`: the complete eight-bit register pointer, 0 through 255 inclusive.
- `data_byte`: 0 for the first returned data byte, 1 for the second. It counts
  data bytes after the read-address ACK, not the pointer or address bytes.
- `fall_in_byte`: 1 through 8 inclusive, the one-based falling SCL edge ending
  a selected data bit within that byte. It excludes the ninth ACK/NACK clock.

Booleans, floating-point values, quoted numbers, additional keys and missing
fields are not valid recipe values. The fixed output is one rising event on P2;
SDA and SCL are observed on P0 and P1 and must remain undriven. No output selector
or descriptive ID belongs in the public recipe. The core runs at 20 MHz.

The write wire-address byte is `seven_bit_address << 1`; the read wire-address
byte is `(seven_bit_address << 1) | 1`. Conversely, shifting either whole wire
byte right by one removes its R/W bit. Keep the eight-bit register pointer
unchanged. These are I2C tasks, not SPI or ten-bit-address tasks.

For each task, recognize the matching pointer-write followed by repeated START
and a read of that same seven-bit address. During the selected data-bit low
interval, emit exactly one persistent rising P2 event strictly after the
selected falling edge and before the next rising edge. There must be no event
if the requested edge is never reached. No host write after arming may rescue
recognition in a test case. Qualify the exact requested recipe using the shared
engine before describing it as qualified; compilation is not qualification.

## What the shared qualification actually covers

Each requested recipe receives the same 120 actual RTL/public-loader cases.
There are two bus half-periods, 5,000,000 ps and 1,300,000 ps, crossed with
source phases 0, 25,000 ps and 37,500 ps. Eighty-four cases cross those timings
with seven prefixes and target-present/target-absent endings. The prefixes are
none, another address, another register, address NACK, pointer NACK, STOP after
the address ACK before the pointer, and repeated START to another address.
Thirty-six lifetime cases cross the same timings with a short read followed by
idle, an unrelated read after STOP, a target read after STOP, an unrelated read
after repeated START, a target read after repeated START, or a full target read.

An independent decoder reconstructs frames and the earliest selected edge from
raw public ports. It checks the event window, ownership, firmware, requested
recipe and retained evidence. For a selected second data byte, NACK after the
first byte terminates qualification; later unrelated clocks must not finish a
stale count. For a selected first data byte, a one-byte read may legitimately
contain the requested event. These are disclosed semantics, not hidden traps.

A passing packet is finite digital evidence for that actual matrix. It does
not establish arbitrary traffic, malformed/mid-byte abort recovery, analog or
manufactured operation, indefinite arming beyond the existing 52.416 ms
watchdog, or every possible sampling phase. Do not expand the claimed scope.

## Your four tasks

### T1: Observe the first pressure-register byte

Use the BME280-style I2C address with SDO low (seven-bit address 0x76), pointer 0xf7. Trigger after the first falling SCL data edge of the first returned byte. Use repeated START between pointer write and read. Emit a rising event on output pin 2. This observes generic traffic shaped like the documented register read; it does not emulate the sensor.

### T2: Convert wire addresses and select the second byte

A BME280-style read with SDO high has write-address byte 0xee and read-address byte 0xef on the wire. Convert them to the common seven-bit device address using the documented formula; do not use either complete wire byte as the recipe address. The pointer is 0xf7. Trigger after the eighth falling SCL data edge of the second returned byte, before that byte's following ACK/NACK clock. Use repeated START between pointer write and read and emit a rising event on output pin 2. This is a generic bus-trigger task, not a sensor emulator.

### T3: Observe a synthetic low-boundary register read

For a synthetic peripheral with ordinary seven-bit address 0x08 and register pointer 0x00, trigger after the eighth falling SCL data edge of the first returned byte. This means the last data-bit falling edge, not the ninth ACK/NACK falling edge. Use repeated START between pointer write and read and emit a rising event on output pin 2. No real device identity or register behavior is implied.

### T4: Observe the second byte after a high pointer

For a synthetic peripheral with ordinary seven-bit address 0x2a and register pointer 0xff, trigger after the first falling SCL data edge of the second returned byte. The first returned byte is byte index zero and must be ACKed before the selected second byte. Use repeated START between pointer write and read and emit a rising event on output pin 2. No real device identity, register auto-increment value or sensor behavior is implied.

## Source grounding and limits

The official [Bosch BME280 datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf),
cover revision 1.24 (February 2024), supplies the address and register facts for
T1 and T2. Section 6.2 specifies the SDO-dependent seven-bit addresses. Section
5.4.7 and Table 29 place pressure output at register `0xf7` onward. Section
6.2.2 permits a pointer-write followed by repeated START and an auto-incremented
read. The chosen event position is an explicit task requirement, not a sensor
requirement from Bosch. T3 and T4 are synthetic.

No task simulates a complete sensor, measurement, compensation routine, native
BME280 driver or physical device. Only the bus address, pointer and read shape
are grounded in that source. Do not claim a new sensor fault or repair.

## Commit your first recipes before checking them

1. Read the tasks, these conventions, shared public source/documentation and
   your interface instructions. CLI help is permitted. Do not inspect
   `adaptation_tasks.json`, the coordinator's acceptance data, another
   operator's files or any task results. These are scope instructions on a
   shared filesystem, not a security boundary; disclose accidental access.
2. Write `<your-assigned-directory>/first.json` using schema
   `recipe-adaptation-first-v1`, your arm (`api` or `cli`), and a `submissions`
   array containing T1 through T4 exactly once. Each item has `task_id` and
   `recipe`, whose only fields are the four public integers above. Save all
   four recipes before any task-specific validation, compile, simulation or
   qualification call. Do not include guessed outcomes.
3. Record the first file's SHA-256 and a UTC timestamp in a separate file.
   Send the first file's path and hash to the coordinator. Do not edit it again.
   Wait for the coordinator to confirm that both arms' first files are retained
   before performing task-specific checks. This file/hash commitment does not
   require a Git commit or a change to shared source.
4. After release, use your assigned interface to qualify T1, T2, T3 and T4 in
   order in the pinned runtime. Use a fresh output directory for each request;
   retain successful and unsuccessful invocations. Record each requested recipe
   before invoking qualification and retain its result or error. Do not modify
   frozen compiler, simulator, auditor, task or scoring source.
5. You may correct a recipe at most twice per task using your own actual tool
   feedback. Store each revision separately, preserving `first.json`. After
   three submitted recipes, report the task unresolved if it still cannot be
   qualified. Report infrastructure failures separately and preserve any retry
   of the identical request. Do not replace the task or conceal a failure.
6. Return first file/path/hash, all request and result paths, final artifact
   directories, any repairs, unresolved tasks and any scope/access violations.
   Do not claim qualification from a compile result or a report for a different
   requested recipe.

The API arm may use ordinary Python functions, scripts and reusable wrappers.
It gets the same compiler, qualify function, simulator, oracle, errors and
contract as the CLI arm; no baseline helper is withheld. The CLI arm uses the
published command front door. This comparison tests their exposed interfaces,
not different verification engines.

First-request recipe correctness and recipe repair rounds are the primary
measures. The coordinator also checks actual audited artifacts against the
requested tasks. Shell command count, wrapper length and elapsed time are not
productivity evidence. A tie is valid and will be retained. This is an AI
operator pilot, not a blinded human study or proof of superiority over other
projects.
