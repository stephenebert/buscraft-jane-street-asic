# Which reply edges meet their deadlines?

Run from the directory containing `static/`. Point `--repo` at the Buscraft
source root and `--trial` at the extracted `experiments/build7/receive_eight`
directory. Python 3.9 or newer is sufficient.

```sh
python3 -B static/landmarks.py --repo ../buscraft-jane-street-asic --trial trial
```

The script checks each handin against its firmware lock. It uses only
the loaded words, the profile rules encoded here, the Build 7 interval
analyzer and the pin-deadlines route table. No draw or pin trace enters
the calculation.

| Primary event | Measured from | Engine | Upper bound (ns) | Latest allowed (ns) |
|---|---|---:|---:|---:|
| SWD enabled bit change | Falling SWCLK | 0 | 86.237 | 920 |
| Microwire D7–D0 change | Rising SK | 0 | 129.200 | 400 |
| 1-Wire zero pull-down | Read slot start | 0 | 7,126.788 | 14,000 |
| DALI first pull-down | End of query including stop | 0 | 4,162,386.788 | 9,166,520 |
| T55xx first high | End of final write gap | 0 | 712,346.237 | 2,048,000 |
| AM230x UART start | End of checksum high | 3 | 349.337 | 165,920 |
| DCF77 UART start | Closing marker rise | 3 | 2,649.337 | 36,920 |
| RC-6 UART start | End of final bit | 3 | 449.337 | 367,480 |

Each engine uses UIOs 0–3 in logical order. For each row, choose the
engine with the smallest worst route cost over slow, typical and fast.
Use the worse setup slack of the two polarities on each leg, breaking
engine ties by index. Keep that engine for all secondary events, including
the first SWD ACK, Microwire dummy bit, releases and 1-Wire presence.
Open-drain responses time the enable pin on the same UIO as the input.

For each qualified instruction path, `interval()` explores all four initial
SRAM slot phases. True predicates take a pin branch or execute a skip.
Allow one extra clock for a two-instruction poll and 399 for the T55xx
400-clock poll. The signed offset moves the input edge to the profile's
time origin. DALI starts counting at query start, RC-6 at the leader and
DCF77 at the fall of the closing 50-clock pulse.

Add three 20 ns clocks for phase and synchronization, then 20 ns minus
setup slack for each leg. The slacks already include 10 ns each way.
For pulse width, charge only the final output leg and assume nonnegative
delay on the first. Round each upper bound up to a picosecond. The
route table checks global and synchronizer slack and has separate output
paths for data and enable. Its sync-to-data register check applies only
to data. Enable timing relies on internal global timing closure.

The diagnostic deadline is case end plus 1,250 clocks. Each first
transition occurs at case tick 104, with 300 extra clocks for DCF77.
AM230x uses the least available time over all 256 byte/checksum pairs.
The reported limits cover valid inputs with the indicated wait, armed
shift or poll already active, clean capture, and valid state and routing.
They leave reachability, earliest times, hold, continuous drive and
message correctness to separate checks. For example, the SWD final bit
must remain driven through +80 ns and a 1-Wire zero must cover +14 µs.
A repeated data bit can produce no edge at all.
