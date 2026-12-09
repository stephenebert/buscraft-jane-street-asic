# One prepared Ethernet frame at 10 Mbit/s

One 50 MHz engine drove a digital Manchester waveform on UIO0 for 57.600 µs. The 576 bits include seven preamble bytes, the start delimiter and a 64-byte MAC frame. A 100 ns bit spans five clocks, so I tried the two closest transitions to its midpoint. Each row uses a separate program for each checksum.

| Transition within bit | Correct FCS | Corrupt FCS | Decoder verdict at all 21 offsets |
|---|---:|---:|---|
| 40 ns | 296 words | 288 words | Accept correct, reject corrupt |
| 60 ns | 284 words | 276 words | Accept correct, reject corrupt |

The [transmitter](transmit.py) prepares the full message and frame check sequence (FCS) before upload. It sends 46 zero bytes to the broadcast address from `02:00:00:00:00:01` with type `88B5`. Counted loops compress repeated bit pairs. The unrolled program for the same valid frame used two instructions per constant level plus six setup and exit instructions. Its 1,060 runs required 2,126 words, above the 512-word limit. The replay checks that the assembler rejects it. The control changes the transmitted FCS from `35 1B F7 87` to `34 1B F7 87`.

## Check the recordings

From this folder, run `python3 -B check.py` with Python 3.11 or later. The [offline checker](check.py) compares the RTL and functional gate program images, peer stimuli and pin traces in [captures.zip](captures.zip). It uses output enable to measure the burst and check every transition. A separate decode uses only the data signal, finds the preamble and samples 25 ns on either side of each inferred transition with offsets from −10 through +10 ns in 1 ns steps. It checks the header, payload and polynomial residue including the FCS.

The decoder knows the bit period and frame length. The tests cover one prepared frame, with no propagation delays, general clock recovery, chip-side packet reception, electrical interface or link partner. The successful checksum rejection belongs to the offline decoder. The experiment is separate from the 30-role draw.

## Repeat the simulation

From the repository root, put Icarus Verilog on PATH and set `B7_PHYSICAL` to the absolute path of `Buscraft-physical.zip`. Choose a new output directory.

```sh
python3 -B -m experiments.build7.packets.ethernet.transmit build/ethernet
```

The shared simulation harness checks the frozen sources and physical archive, loads and reads back each image through the public loader, starts engine 0 once per case and compares fresh records with the archive.
