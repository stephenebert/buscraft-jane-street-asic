# Conventional sensor circuit comparison

September 24, 2026. Record this gate before implementing and measuring the
ordinary RTL comparator. This is a separate experimental module; the chip RTL
and earlier software/ISA results stay intact.

## Purpose and interface

Implement the complete selected [wire contract](tmp117-pin-contract.md) with
an ordinary I2C finite-state machine, registers and countdown. Use this as the
hardware cost baseline for future programmable proposals. Its success is not
a new protocol-emulation architecture or an originality claim.

The standalone module has a 20 MHz clock, synchronous active-low reset,
enable, four resolved input pins and separate four-bit output/data enables.
SDA is P0, SCL is P1, ALERT is P2, and P3 stays undriven. The output data latch
is always zero. A two-stage input synchronizer is consumed on the following
clock, just as in the existing pin model.

A small setup interface accepts `cfg_write`, a two-bit address and 16-bit
data only while enable is low. Addresses 0/1 set initial/next temperature;
2/3 set low 16/high 3 bits of a 19-bit conversion duration. Configuration
persists between runs. While disabled, the sensor resets to the configured
initial temperature, shutdown, ready clear, DR enabled and active-low ALERT.
A zero duration is treated as one clock when a conversion starts.

Runtime setup prevents synthesis from turning the selected old/new values
into a one-bit fixed-value selector. Charge the setup registers and decoder
to this comparator. A physical host transport, pads, clock tree and routing
are excluded and must remain explicit exclusions in any area result. This
parallel setup interface is not a proposed production-chip pin interface.

## Behavior

Use address `0x48` and pointers 0/1. Pointer selection survives STOP and
completed reads. Configuration accepts only shutdown/one-shot, POL and DR;
unsupported writes NACK. Commit on the synchronized rising edge of the final
configuration-byte ACK. Trigger starts the countdown, independently of SCL.
At expiry, update temperature, set ready and return to shutdown.

Snapshot and clear ready on the synchronized read-address ACK rising edge.
Both returned bytes retain that snapshot. Completion precedes simultaneous
read or write. Configuration acceptance is decided at bit eight, as in the
existing pin model; a busy retrigger rejected there stays rejected through
the ACK. Early NACK/STOP aborts a response without restoring consumed ready.
Longer reads release the bus. Unsupported bytes NACK and recover on START.

The full selected subset includes state and ordering; it does not include
analog conversion, EEPROM, averaging, continuous mode, thermal flags,
general-call reset, SMBus alert response or complete TMP117 conformance.

## Acceptance and disproof

An independent cocotb controller must exercise configuration/trigger, reads
before completion, idle and SCL-stalled completion, old/new values,
read-clear, a completion during a returned word, and read events at offsets
-2, -1, 0, +1 and +2 clocks around the deadline. Expected words and deadlines
come from the declared contract and controller edges, not RTL internals or
the Python target. Include the corrected and deliberately faulty double-read
controllers and representative malformed transactions.

Reject the implementation on a wrong ACK, word, deadline, snapshot, side
effect or driven pin. Record any detected defect and fix before synthesis.
Measure mapped standard-cell area only after this gate passes, using the
existing IHP CMOS5L library. Record tool/library/source hashes. No routed-fit,
power, timing-closure or superiority claim follows from synthesis alone.

The concurrent 64-word ISA attempt has its own outcome. A failed construction
is not proof of ISA impossibility. A new hardware mechanism must satisfy this
complete workload and earn its extra logic against this ordinary comparator.
