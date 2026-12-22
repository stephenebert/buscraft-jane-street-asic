# Eight temperatures on mainline Linux

I went back to the EMC2103 first. I knew the sixth reading should be 26.5 °C. I had Buscraft refuse the read address instead. Here's what I saw in the Linux console.

```text
MATRIX_SAMPLE 5 errno=0 value=20500 ms=159270
emc2103 0-002e: reg 0x00, err -121
MATRIX_SAMPLE 6 errno=0 value=20500 ms=188420
```

The driver logged the error. My program saw a successful read and the same 20.5 °C it had just seen. In the [recordings](adapter/recordings.zip), open `draw/rtl/emc2103/challenge/`. Transfer 77 in `exchanges.jsonl` has no reply byte. In `clean/`, the sixth read returned 26500.

I ran [Linux at c912c0c963de](https://github.com/torvalds/linux/commit/c912c0c963de8cfd561de2f7711a06eb3a623f6c) in ARM64 QEMU against the 50 MHz RTL and again against the routed gates without propagation delays. The guest reported 7.4.0. I used the same sensor and checker programs as on Linux 7.3.8.

## What came back after a missed ACK

The sensor withheld one read-address acknowledgement. My virtual adapter chose which error to return to Linux. All eight drivers below returned the same temperatures on both kernels.

| Driver | Adapter returned −121 | Adapter returned −6 |
|---|---:|---:|
| DS1621 | −0.438 °C | 0 °C |
| LM77 | −7.5 °C | 0 °C |
| LM63, ADM1025, LM95241 | −121 °C | −6 °C |
| AD7414 | Previous 28 °C | Previous 28 °C |
| ADM1029 | −121 °C | Untested |
| EMC2103 | Previous 20.5 °C | Untested |

Of the [27 drivers I picked](../../evidence/README.md#one-missing-ack), 20 returned the error and six gave me numbers. The other one, [DS620, had been removed](https://github.com/torvalds/linux/commit/d36ce91ff0840e93c6d27eba5788b410a8438f24). I kept both failed boots.

I reused the [draw of 12](../twelve-drivers/). Nine returned the error and two gave me numbers. I still hadn't enabled the LTC2991 channel I asked for. On the 11 working profiles, the checker caught all 33 faults and stayed quiet on the other 121 samples in each model.

I repeated the first six with [local changes to the drivers](drivers/). All 24 failed reads returned the intended error, two error codes on two models for each driver. The other 240 paired reads agreed. I haven't had these changes confirmed upstream.

## What changed when I waited a second

I disconnected both simulated wires from the DS1621 and read zero. When I reconnected them and read again, the GPIO call count stayed at 1,671. Both kernels gave me zero.

I added a one-second sleep before the retry. Linux 7.3.8 still gave me zero. Mainline made 743 GPIO calls and got 28 °C. The [cache interval](https://github.com/torvalds/linux/commit/804dcf820a6964a3645d91a95e7168fdd2d2a085) went from 750 ticks to 750 milliseconds. At 100 ticks per second the old interval was 7.5 seconds.

The [GPIO and HX711 recordings](peripherals/) include that comparison, the LM77 retry and the scale test. The scale driver still returned two stale readings. The checker raised three alarms. Linux discarded one of the three frames while switching back to input A.

## Check the recordings

From the repository root, with Python 3.11 or later and the standard library, run

```sh
python3 -B experiments/linux-mainline/verify.py
```

The [case list](adapter/cases.csv) gives the directory for each of the 138 adapter boots. Two couldn't bind DS620. Four got as far as setting up LTC2991. Across the 136 boots with bus traffic, the [verifier](verify.py) decodes the pins and checks 9,752 transfers against the 7.3.8 recordings. All 1,280 Linux results matched after I left out the guest timestamps. The GPIO and scale runs are separate.

[Boot Linux against the RTL](live/) · [Inspect the six changes](drivers/controls.patch) · [Follow the original two zeros](../../docs/reviewer-start.md#two-drivers-reported-a-temperature-the-sensor-never-sent)

These are simulations. The guest clock and the chip clock advance independently. I didn't measure physical I/O timing.
