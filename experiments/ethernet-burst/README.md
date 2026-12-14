# What happens at the minimum Ethernet gap?

The [four-engine receiver](../build7/ethernet_rx/) sampled every bit correctly
but accepted **neither of two different valid frames** at the minimum gap.
It produced one bad CRC result for a mixture of their bytes. At 880 µs
between starts, it accepted all 18 control frames.

I ran each schedule on the 50 MHz Build 7 RTL and functional gates. The
[public pin recordings](captures.zip) matched byte for byte across models.
Each model saw 122 frames, including probes, and recovered all 70,272 bits.

## What arrived

Each digital input had seven preamble bytes, a delimiter and a 64-byte MAC
frame including a correct FCS. At 10 Mbit/s that takes 57.6 µs. A gap of
96 bit times adds 9.6 µs, giving 67.2 µs between starts. The final two
frames of each run probed recovery. Each began 880 µs after the previous
start, with no reset or reload. Recording continued another 880 µs after
the last start.

| Traffic before the two probes | Decisions for that traffic | Probes accepted |
|---|---|---:|
| 16 frames, 880 µs between starts | 16 good | 2/2 |
| 2 different frames, minimum gap | 1 bad | 2/2 |
| 2 identical frames, minimum gap | 1 good | 2/2 |
| 12 frames, minimum gaps | 1 bad | 2/2 |
| 13, 16 or 32 frames, minimum gaps | 1 bad in each run | 0/2 in each |
| 13 frames, 60 µs extra idle before frame 13 | 1 bad, then frame 13 good | 2/2 |

All other frames had **no separate decision**. Where both probes went
unanswered, the sampler still recovered them. The test ends after those
two probes and cannot say how long that loss of alignment lasts.

## Which bytes reached the CRC?

In the changing pair, the [CRC engine](../build7/ethernet_rx/crc.py) read
all odd bytes of frame 1 and all even bytes matching frame 2. The frames
share the same header. Exactly 25 bytes differed from frame 1, at zero-based
MAC offsets 14, 16, …, 62. The CRC engine correctly rejected that mixture.
Repeating the same frame concealed the overwrite, but still gave only one
decision.

The [even-byte writer](../build7/ethernet_rx/receiver.py) keeps storing
while the odd-byte writer holds READY high. In the spaced control, CRC
checking took 669.88–671.96 µs. READY stayed high for 800.02 µs, falling
857.887 µs after the first preamble began. At minimum gaps frame 13 ran
from 806.4 to 864.0 µs. The odd writer therefore started checking the next
header during that frame. Moving its start to 866.4 µs restored reception.
These runs use one launch phase at nominal rate with no injected jitter,
propagation delays or physical link. They establish neither a safe minimum
spacing nor a limit for other firmware.

## Check or rerun

From the repository root with Python 3.11 or later, run the offline check.

~~~sh
python3 -B experiments/ethernet-burst/verify.py
~~~

The [checker](verify.py) regenerates the input edges and checks both halves
of every bit, sampler strobes, byte selection and the READY/DONE handshakes.
It decodes the 64 CRC input bytes from pins 5 and 6 and verifies each decision
by independent polynomial division. The [results](results.json) include
timestamps in picoseconds from capture start, rejected byte strings and
separate SHA-256 digests for both models. Each identical trace is stored once.

To rerun, use Icarus Verilog (tested with 14.0 development revision
`5591c2dde`), Git with commit `0412b55` available locally and the
[physical archive](../../docs/current-release.md). Choose a new directory.
Omit `--gates` to run RTL alone.

~~~sh
python3 -B experiments/ethernet-burst/replay.py \
  --physical /path/to/Buscraft-physical.zip --out build/ethernet-burst --gates
~~~

The [runner](replay.py) extracts the submitted test rig into scratch so its
original assembler hash check stays intact. It checks the physical kit and
18 registered inputs, loads all four programs through the normal pins and
compares fresh captures to the saved hashes. The four program images match
both the current assembler output at `6c58c61` and the release recordings
in `Buscraft-receive-retry.zip` under `ethernet/integrate/{rtl,gates}`.
