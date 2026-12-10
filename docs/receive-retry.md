# Ethernet reception and an immediate Linux retry

The [Linux retry test](../experiments/build7/linux_retry/) and [Ethernet receiver](../experiments/build7/ethernet_rx/) both used a simulation of the same 50 MHz [hosted netlist](../results/build7/submission.json).

- [Ethernet firmware and testbench](../experiments/build7/ethernet_rx/)
- [Linux 7.3.8 harness and checks](../experiments/build7/linux_retry/)
- [Driver patches](../experiments/build7/driver_matrix/patches/)

## Check the recordings

Download `Buscraft-receive-retry.zip` from the [review package](current-release.md#get-the-review-package) and check its hash against the [release manifest](../results/build7/submission.json). Extract it into an empty folder and run the following command there with Python 3.11 or later. It uses only the standard library.

```sh
python3 -B verify.py
```

The verifier reads saved pin transitions and QEMU logs. It also tests whether altered evidence is rejected. A successful check reproduces the four missed bursts below and the incorrect Linux readings. It does not run a simulator or boot a kernel.

## Receiving Ethernet

The [earlier transmitter](../experiments/build7/packets/ethernet/) knew the payload and checksum before upload. For reception I changed the payload after loading the engines. One sampled a digital Manchester signal, two alternated byte stores and one computed CRC-32 from shared memory. The programs used 133, 266, 428 and 399 of their respective 512 words in that order.

Open `ethernet/README.md` in the ZIP. In each of the three delay simulations, the first frame passed. A damaged checksum and a changed payload each failed the CRC. A bad delimiter produced no decision. Two new frames then passed without a reload. All 64 bytes matched the input in each of the 15 frames with a valid delimiter.

| Sampler alone at 10 Mbit/s | Fast | Typical | Slow |
|---|---:|---:|---:|
| 5 ns bounded jitter, −100, 0 and +100 ppm | 60/60 | 60/60 | 60/60 |
| 6 ns bounded jitter, nominal rate | 19/20 | 19/20 | 18/20 |

Each setting used 20 start phases per rate and corner. A pass required all 576 bits, including synchronization. In a separate full-receiver replay on RTL and functional gates, five bits changed in one 6 ns case. The receiver rejected the frame and accepted the next one. The ZIP includes the delayed pin records. For the exploratory 1,800 isolated RTL runs it compares summary rows and trace hashes only.

Four input transitions in the functional sweep coincided with rising clock edges. The decoded bits agreed, but two strobes differed by 20 ns. Moving those four inputs 1 ps earlier or later made RTL and gate traces identical for each schedule. Those controls resolve digital event ordering. They cannot measure physical setup or hold margins.

**Throughput limit.** The fixed frame took 57.6 µs at nominal rate. Checking its CRC took about 671 µs more. I spaced frame starts about 880 µs apart. This tests digital reception of spaced frames. It leaves continuous traffic, other lengths and the physical link untested. The simulator applied propagation delays but skipped timing checks, including conditional SRAM checks.

## Retrying a temperature read

In the [Linux 6.12 experiment](../experiments/build7/driver_matrix/) I waited for cache expiry. On Linux 7.3.8 I also tried reading immediately. In `linux/pin-retry/README.md` compare calls 8 and 9. The watcher flagged the missing acknowledgement on call 8. The stock drivers then served call 9 from cache, so the watcher saw no second transfer.

| Driver | Adapter error | Stock reading twice | Fresh reading after the local fix |
|---|---|---:|---:|
| DS1621 | `ENXIO` | 0 °C | 28 °C |
| DS1621 | `EREMOTEIO` | −0.438 °C | 28 °C |
| LM77 | `ENXIO` | 0 °C | 32 °C |
| LM77 | `EREMOTEIO` | −7.5 °C | 32 °C |

I ran each row on RTL and functional gates without propagation delays. In all eight comparisons the patched drivers returned the error first, then issued four transfers for DS1621 or six for LM77 on retry. The fixes still accepted genuine zero and −7.5 °C readings. Both patches remain local and have no upstream confirmation.

The 7.3.8 study totals **48 QEMU boots and 472 reads**. The two simulated chip models account for 32 boots and 368 reads. A software adapter alone accounts for 16 boots and 104 reads. These counts are separate from the earlier 11-driver study. The guest could pause between exchanges, so these recordings do not measure real-time Linux latency.
