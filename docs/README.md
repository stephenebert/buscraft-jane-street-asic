# Buscraft documentation

[Try a fault offline](current-release.md#get-the-review-package) · [Watch the replay](reviewer-start.md#one-minute-hx711-replay) · [Judging criteria](judges-brief.md#judging-criteria)

| Question | Where to look |
|---|---|
| What did the four engines do together? | [Three active buses and single faults](three-buses.md) and [shared memory](../examples/build7/bridge/README.md) |
| Can the chip drive a bus? | [SPI, I²C and simultaneous UART](controllers.md) and [CAN with separate TXD and RXD](../experiments/build7/can_transceiver/) |
| What can I try or check myself? | [Linux CAN and USB, emulated Pico, logic proofs, power estimates and offline lab](build7-experiments.md) |
| How do I check Ethernet reception and Linux retries? | [Ethernet receiver](../experiments/build7/ethernet_rx/) · [Linux retry tests](../experiments/build7/linux_retry/) · [Recordings and limits](receive-retry.md) |
| What carried over? | [Results by origin](results.md) and [6×4 to 8×4 migration records](../results/build7/README.md#migration-records) |
| Where were the limits? | [SPI and UART timing](serial-timing.md) and [physical checks](current-release.md#physical-implementation) |
| What is on the chip? | [Hardware and placement](current-hardware.md) · [Instruction set and loader](isa.md) |
| Where is the code? | [Source map](repository-guide.md) and [build instructions](build-and-bringup.md) |
| What can I verify offline? | [Release guide](current-release.md) and [artifact provenance](submission-provenance.md) |

The [archive](archive/README.md) lists earlier designs, test plans and retired workflows.
