# Evidence for the 50 MHz design

[How to check the files](../../docs/current-release.md) · [Results by origin](../../docs/results.md) · [Selected hardware](../../docs/current-hardware.md)

The 50 MHz circuit has four engines with profile `0701`. The top name ends in `flex6` for compatibility. Match the gate netlist by SHA-256, `40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a`.

## Firmware and host tests

| Question | Evidence |
|---|---|
| How do I check Ethernet reception and Linux retries? | [Ethernet receiver](../../experiments/build7/ethernet_rx/), [Linux retry harness](../../experiments/build7/linux_retry/), [driver patches](../../experiments/build7/driver_matrix/patches/) and [recordings](../../docs/receive-retry.md) |
| Did the chip drive the buses? | [All four SPI modes](spi_modes/), [delayed bursts](spi_modes_delay/), [SPI and UART](spi_uart/), [I²C](i2c_controller/), [sigrok output](controller-decode.json) and [CAN with separate pins](can_transceiver/) |
| What did the 30 prepared programs transmit? | [Task table](../../experiments/build7/census/TASKS.md) · [PXX1 and catalogue recordings](census/) · [I²S recovery](../../experiments/build7/census/isolation/README.md) |
| Which tasks did the first draw select? | [Draw and decoders](../../experiments/build7/blind/README.md) · [Original and supplemental pin captures](blind/) |
| Could the programs handle inputs chosen later? | [Three live responders](reactive/) and [30 transmit roles with a live byte](live_data/) |
| Can I reproduce the examples? | [Fresh functional-gate comparison](examples.json) for the three-request counter, bridge and six start schedules |
| Did the word test match at the gates? | [516,933 host exchanges and 260,918 pin samples](words/) with an offline checker |
| What happened on retry? | [One-engine Modbus](modbus.json) and the separate two-engine client recording in the quick kit |
| Did the other buses change? | [Concurrent and isolated faults](concurrent.json) |

## Migration records

The [results table](../../docs/results.md) shows where each workload originated and which earlier tests ran again at 50 MHz.

| Question | Evidence |
|---|---|
| What reached Linux? | [200 guest boots](linux.json), [decoded HX711 readings](replay.json), [SocketCAN](socketcan/) and [USB enumeration](usb_device/receipt.json) |
| Which older outcomes survived? | [30 historical groups](history.json) and [SPI comparison](spi.json) |

## Implementation and timing

| Question | Evidence |
|---|---|
| What set the clock choice? | [HX711 delay samples](hx711-sdf.json) and the [separate 60 MHz limit](sixty-screen.json) |
| Was the FPGA tested? | [FPGA fit](fpga.json) and [mapped simulation](mapped.json). No hardware measurements. |
| Do the RTL blocks and wiring implement the reference for one clock edge? | [Whole-chip proof record](whole/proof.json) and [scope and replay](../../test/build7_whole/) |
| Do the gates implement the RTL? | [Proof](equivalence.json) and [fresh replay with address-swap control](proof.json) |
| Which files were checked locally? | [Qualification hashes](qualification.json) for the original working set. The offline kit contains a selected subset. |
| Which hosted files match? | [Run identity](hosted.json), [stream comparison](comparison.json), [prechecks](prechecks.json), [power and ground connectivity, routing checks and LVS](signoff.json), [HX711 paths](hx711-bound.json) |
| What should I download? | [Submission manifest](submission.json) and [verification instructions](../../docs/current-release.md) |

The production workflow ran in the private engineering repository on commit `d4c9104f1636c4fc74d7002ef7b7c588ccdb73af`, run `47674780883`. The archived layout passed all ten official Tiny Tapeout prechecks. The hosted netlist and DEF are byte-identical to the ones used locally. The GDS streams match after removing library and structure timestamps, and all three SDFs match after removing the date headers. The original files retain their own hashes. The [source list](../../experiments/build7/qualification-inputs.sha256) allows comparison without access to that repository.

The hardware observations come from simulation and layout analysis. No bench or silicon was measured. The proof treats the five SRAM instances as identical black boxes with common symbolic outputs.

The new example comparison covers 176 byte-identical counter records and 18 bridge files. The three-bus case compares the last value at each simulated picosecond. The gate simulator wrote 46 extra intermediate rows per schedule. All 8,964 settled events and decoded results agreed. Source manifest hashes in the records refer to the working copies when tested, before the final text and release records were added.
