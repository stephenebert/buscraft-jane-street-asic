# Independent PXX1 pin check

Can one unchanged program turn four different 16-byte inputs into framed pulses, including the checksum and inserted zeros? Pin 0 carries the answer. The [judge](judge.py) sees transitions at the public pins. It does not import the transmitter or inspect the engine.

The peer supplies an already packed 16-byte body, including flags, every 9 ms. The chip must supply both delimiters, checksum, stuffing and timing. This measures the digital link. Channel packing, radio operation and the choice of the next input time are outside the claim. The first and fourth cases are synthetic bit patterns, with no claim about valid receiver settings.

| Input | Body, hexadecimal | CRC | Inserted zeros |
|---|---|---|---:|
| Zero | `00000000000000000000000000000000` | `0000` | 0 |
| Eight neutral channels | `03000000044000044000044000044000` | `21A3` | 0 |
| Eight upper channels | `1D800001E8FF00EC8758CFA0D01EC727` | `0D76` | 2 |
| All ones | `FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF` | `FC87` | 26 |

A fifth input repeats zero. It tests reuse after the longest frame and supplies a real next falling edge for the fourth closing flag.

## What the two checks establish

1. The local judge checks output ownership, 8 µs low widths, 16 or 24 µs falling-edge intervals and 9 ms between starts. The ±100 ns tolerance is a test choice of five engine cycles. The long high idle following a closing zero has no transition at the nominal bit end. The judge checks that last low pulse and the idle, excluding the idle from bit-period statistics. It strips a zero after each run of five ones inside the flags and requires exactly 144 remaining bits. It computes the 16-bit checksum by polynomial division, following the [OpenTX byte recurrence](https://github.com/opentx/opentx/blob/794b55ea24bb79e7c624d45c671dc0b588ba0e65/radio/src/pulses/pxx1.h). The single-byte remainders were compared with all 256 [OpenTX table entries](https://github.com/opentx/opentx/blob/794b55ea24bb79e7c624d45c671dc0b588ba0e65/radio/src/crc.h). See also [field order](https://github.com/opentx/opentx/blob/794b55ea24bb79e7c624d45c671dc0b588ba0e65/radio/src/pulses/pxx1.cpp) and [pulse periods](https://github.com/opentx/opentx/blob/794b55ea24bb79e7c624d45c671dc0b588ba0e65/radio/src/pulses/pxx.h).
2. The unmodified [DSView PXX1 decoder](https://github.com/DreamSourceLab/DSView/blob/2e9e2c8e726df4ef5687d39b83d4f797cc44b574/libsigrokdecode4DSL/decoders/pxx1/pd.py) receives only pin 0. It reports the CRC bytes without testing the arithmetic. It classifies a bit on the next falling edge, so the expected annotations cover four complete frames and the final repeat through its CRC. No artificial edge completes the recording. The checks require 99 decoded bytes, nine flag annotations and five CRC annotations. The lightweight Python adapter and the optional sigrok command run the **same** upstream decoder.

The judge also alters three copies of the capture. It lengthens a low pulse by 500 ns, changes the first CRC bit of the zero frame while preserving pulse widths, and delays the next frame by 500 ns. Each copy must fail for its intended reason.

## Replay a series

Run from the repository root with Python 3.11 or later. Set `TRACE` to a saved series `pins.csv`. The first command works offline without external decoders and reports `dsview` as null when the adapter is disabled.

~~~sh
python3 -B -m experiments.build7.census.pxx1.judge "$TRACE"
~~~

For the upstream check, obtain the two pinned decoder files in a scratch directory. The judge checks their SHA-256 digests. Set `B7_PXX1_DECODER` for the adapter. Supply `--sigrok-dir` to additionally run the C decoder runtime in Docker. The runtime uses the [existing pinned image recipe](../../../independent_i2c_decoder/Dockerfile). The container runs with networking disabled and receives just the public output waveform and decoder files over standard input.

~~~sh
D=$(mktemp -d)
URL=https://raw.githubusercontent.com/DreamSourceLab/DSView/2e9e2c8e726df4ef5687d39b83d4f797cc44b574/libsigrokdecode4DSL/decoders/pxx1
for file in pd.py __init__.py
do
  curl -fsSL "$URL/$file" -o "$D/$file"
done
export B7_PXX1_DECODER="$D/pd.py"
docker build -t protocol-independent-i2c:4dccfc19c9eb16be experiments/independent_i2c_decoder
python3 -B -m experiments.build7.census.pxx1.judge "$TRACE" --sigrok-dir "$D"
~~~

The full verifier checks the pin traces, the three mutations and agreement between the archived reports on every run. It prints `SKIP` for each PXX1 runtime omitted. From the root of [`buscraft-review-50mhz-r2`](../../../../docs/current-release.md#check-the-tagged-checkout), use the environment and files above to run both runtimes and compare their outputs with the archived reports, including the sigrok-cli waveform and output hashes. The separate `--decode` option reruns the catalogue decoders.

~~~sh
python3 -B -m experiments.build7.census.verify --sigrok-dir "$D"
~~~
