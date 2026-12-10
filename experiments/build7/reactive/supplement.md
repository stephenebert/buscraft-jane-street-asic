# Additional responder checks

These cases were written after the three firmware images were sealed. They
use the same images, fixture rates and frozen 50 MHz models as the [registered
test](PLAN.md). They do not contribute to its score. Each row adds one fresh
session on RTL and on the hosted functional netlist. The two captures agreed
byte for byte in each row.

| Role | Additional exchanges and observed responses | Output change after clock fell, extra session | Two registered sessions combined |
| --- | --- | ---: | ---: |
| I²C | Four correct CRC-8 replies. Address 0x33 went unanswered first, twice consecutively and last. | 73–133 ns | 63–127 ns |
| Native SD CMD8 | Seven pairs. Each single-bit CRC-7 error drew silence, then the same argument with correct CRC drew R7. Each CRC position was flipped once. | 57–77 ns | 57–77 ns |
| MDIO | 13 frames. Registers 16 and 17 read zero at reset and retained their written values. Register 18 returned XOR twice. PHY 2 traffic left PHY 1 unchanged. | 53–73 ns | 43–73 ns |

The registered SD negatives always flipped the low CRC bit. The original MDIO
direct reads covered register 17, with register 16 contributing to XOR. The
new fixtures use a serial CRC calculation independent of the registered
polynomial division. The verifier also compares both calculations for all
65,536 input pairs and all 256 check bytes in both CMD8 and R7. This exhaustive
comparison applies only to the software oracles. The [record](../../../results/build7/reactive/supplement/result.json)
gives exact inputs, hashes and timing per session. SD inputs are check byte
and CRC error mask. MDIO entries are PHY, register, write value and read reply.

The additional checker follows data and output enable at every captured
change. It permits at most one change of drive state or driven bit per clock
low interval and none while high. For I²C it checks release at boundary setup
and compares the time and direction of every SDA transition while SCL is high
with the host sequence. Each registered I²C session had 22 STARTs including
repeated STARTs and 12 STOPs. The extra session had 12 and 8 respectively.

For each of the nine distinct traces, a synthetic fault passes the original
sample checks and fails this additional check. The I²C fault extends an ACK
into repeated START setup, creating a false STOP. The other faults invert a
driven bit for 100 ns starting 200 ns after the rising edge. These are checks
on altered copies of the captures. No such faults appeared in the original
traces. All times describe functional simulation without SDF. They do not
establish physical timing margins or full protocol compliance.

From the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout), check all saved traces with
`python3 -B -m experiments.build7.reactive.supplement`.
With the same physical archive and simulation dependencies as the registered
run, add `--simulate /path/to/fresh-directory --physical /path/to/Buscraft-physical.zip`
to regenerate the three extra sessions and compare against the saved record.
Use `--primary /path/to/registered-runs` to check a fresh set of the original
six sessions in place of the saved ones.
