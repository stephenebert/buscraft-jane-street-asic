# Buscraft under load

- [Download the recordings and verifier](../../../results/build7/under_load/Buscraft-build7-under-load.zip)
- [Results by origin](../../../docs/results.md)

## Can a sensor fault interrupt the other engines?

In six paired runs with [cell delays](../../timing-runs/), I changed one HX711 reply while two engines passed SPI bytes and their checksums to UART. The checker stayed quiet on every healthy run and flagged frame 4 once in every faulty run. Frame 5 was correct. Five SPI reply samples fell inside each alarm while UART was sending a byte. Each pair had identical SPI and UART signals.

At a 4 µs gap all 50 requests went through. At 0.5 µs the bridge skipped eight whole requests in each run. All 48 probes after the pauses passed. The simulator can see whether the chip drives MISO. A physical host would need pacing or a handshake to know which frames it can safely send.

**A short test hid a limit.** With 2.86 µs between 17.5 µs requests, the first 256 passed. The longer RTL run lost requests 302, 604 and 906. With a 2.90 µs gap, 4,096 of 4,096 passed on RTL and 1,024 of 1,024 on functional gates. That is about 49,020 payload bytes/s for this traffic pattern. The long streams continued after the sensor test ended.

## What survived a rejected write?

One host wrote one to six bytes over SMBus with packet error checking or a custom SPI format with CRC-16. The other host read the block back. The hosts took turns. All 40 reads returned the last accepted block after 24 valid writes and 16 rejections. The two programs were fixed before the local payload draw. I wrote the decoder after seeing the first captures. The pin files from RTL and functional gates matched. This test used no propagation delays.

## Where does the clock start?

The four-engine test measured **59.710 ns at most between chip pins** over 1,074 changing data bits. The two traffic schedules also changed the sensor clock phase. They cannot isolate how much latency traffic added.

In a [separate comparison at the reader](../../matched-reader/) I kept the clock edges, jitter and wire delays fixed and turned the other three engines on. At each delay corner all 107 data-line transitions matched the run with just the sensor. The latest in-budget change took 84.412 ns in both runs at the slow corner.

In the earlier single-engine test I timed the round trip **at the simulated reader**. I included both external delays. Inside the chip I count [only cell delays for this test](../../timing-runs/). I varied clock period, jitter and input delay. All 2,100 in-budget responses met 100 ns. The slowest took 84.962 ns. When I added 20 ns to the input wire, 31 data bits and two selection pulses arrived late across the same 100 pulses at three corners. Zero-delay RTL saw no misses. All 300 recovery responses were on time and are included in the 2,100. No board or silicon was measured.

## Verify the recorded pins

From the checkout root with Python 3.11 or later, extract into a fresh directory.

~~~sh
unzip results/build7/under_load/Buscraft-build7-under-load.zip -d build/under-load
cd build/under-load
python3 -B verify.py
~~~

The [review package](../../../docs/current-release.md#get-the-review-package) contains the same ZIP. The SMBus checker now follows the target’s output enable throughout each recorded SCL-high interval. It rejects a case where both host and target pull SDA low during an address bit, even though the bus data stays unchanged. Both original recordings passed this check and all eleven altered traces per model were rejected. The verifier checks the file inventory, decodes the saved pins and tests altered recordings offline.

## Run new simulations

The archived scripts in `stress/`, `stream/` and `signals/` check for the original checkout (`dfd15f75`). To use this repository instead, follow **Recreate the under-load experiments** in the [release notes](https://github.com/stephenebert/buscraft-jane-street-asic/releases). Those instructions change the revision check in a temporary copy and use the [review tag](../../../docs/current-release.md#check-the-tagged-checkout) with the routed netlist from Tiny Tapeout run `47674780883`.
