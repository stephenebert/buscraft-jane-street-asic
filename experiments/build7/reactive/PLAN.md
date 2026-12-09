# Can firmware answer a question it has not seen?

The 30-role test mostly sent prepared messages. Here the controller supplies
new values after assembly. Each responder must read them from the pins,
retain state or check a request, and return a computed or posted answer.

## Selection and limits

Start with the [pinned decoder inventory](../census/external/inventory.json).
Among eligible decoders, require exactly two required channels and no one-of
channels. Keep a separate controller-supplied clock and one bidirectional
data line. This leaves four targets. AVR PDI uses reset, Maple interleaves
lines, PS/2 uses the device clock, stepper and TLC5620 are one-way, USB uses
a differential pair and Wiegand uses a pair of pulse lines. The catalogue is
external. The filter, role definitions and tests are ours. The test deliberately
favors clocked two-wire devices. Earlier work includes I2C, MDIO, SD and SWD
traffic. The blind part concerns the author sessions and test values. No
claim of four previously unknown protocols or standards compliance follows.

[Author brief](TASK.md) and [peer](peer.py) define the exact subsets. Based on
[NXP UM10204 §3](https://www.nxp.com/docs/en/user-guide/UM10204.pdf),
[TI TLK3131 management frames](https://www.ti.com/lit/ds/symlink/tlk3131.pdf#page=31),
[SD Physical Layer Simplified Specification, CMD8 and R7](https://www.sdcard.org/downloads/pls/)
and [Arm ADIv5, SWD transfers](https://documentation-service.arm.com/static/5f900abff86e16515cdc063b#page=112).
The register functions, dummy zero, artificial busy response and two-byte CRC
service are test choices. The CRC service is not SMBus PEC.

## Two commitments

1. Register this directory, the peer, grading rules and shared testbench hashes
   on the private branch study/build7-reactive-plan. For either registration,
   use the first drand quicknet round scheduled at least 60 seconds after
   GitHub's branch_creation timestamp. Round n starts at Unix second
   1692803367 + 3(n−1). Fetch api and api2.drand.sh, require identical signatures,
   verify BLS and reject the same signature on n+1. Seed = SHA256(raw signature).
   Take the first three IDs sorted by SHA256(seed || ":" || ASCII id), then ID.
2. Give each selected role to a fresh AI coding session with the author brief,
   production assembler, ISA, RTL simulator and a public example (seed b'example').
   No grader, private values, web or prior solutions in the brief. These are
   instructions on a shared filesystem, not a security sandbox. Authors can
   iterate on the example. Lock their first submitted sources and image hashes
   on study/build7-reactive-firmware before retrieving the second beacon.
   Use its seed followed by byte 0 then byte 1 as the two session seeds for
   [peer.py](peer.py). No resampling, role substitutions or hidden fixes.
   Private GitHub event records can later be inspected with the commit history.
   They lack public contemporaneous witnessing.

## Scoring

Use one fixed image per role on frozen Build 7 at 50 MHz, engine 0 only.
Run both sessions on RTL and on the hosted functional netlist, without SDF.
The [pin harness](../blind/pins_tb.sv) loads and reads back every word once
per session. It aborts on stops, collision, unknown pins and host intervention.
[Grade](grade.py) checks the full peer stream through the common capture reader,
sampled line ownership, data and stability, boundary release and stray pulses.
Flip the first, middle and final driven sample records separately and require
three rejections per passing capture. Report a pass only if all four traces
pass and the RTL and gate records match exactly for each session. Report every
drawn role, including any failures or unbuildable entries. Identify repairs
separately. This checks functional simulation at fixed rates, not analog margins,
all possible request sequences or measured hardware.
