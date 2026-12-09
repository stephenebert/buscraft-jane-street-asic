# CAN, LIN and SMBus on the same chip

One upload starts four engines at 50 MHz. Each test sends three rounds of
overlapping CAN, LIN and SMBus traffic. A good request on each bus gets a
reply. A bad CAN CRC then suppresses the ACK, a bad LIN identifier parity
bit suppresses the reply, and SMBus rejects an unsupported command. All
three answer new valid requests without another upload or reset.

| Engine | Route | UIO pins | Program |
| --- | --- | --- | --- |
| 0 | `3A98` | CAN on 0, strobe on 1, data on 2, verdict from 3 | [CAN sampler](can_ack.py), 284 words |
| 1 | `BC21` | Observe 1 and 2, publish CRC feedback on 4 and verdict on 3 | [CRC-15 and verdict](can_ack.py), 140 words |
| 2 | `000D` | LIN on 5 | [Two protected IDs](lin.py), 132 words |
| 3 | `00F6` | SCL on 6, SDA on 7 | [SMBus Process Call](smbus.py), 132 words |

The CAN frame has a standard identifier and one data byte at 125 kbit/s.
LIN runs at 19,200 bit/s with an enhanced checksum. SMBus runs at 100 kHz
at address `0x2A` without packet error checking. The CAN loopbacks occupy
real protocol pads in the design. The fixture models digital levels and
omits transceivers, CAN arbitration, error flags and automatic retries.

## Run from the repository root

Use Python 3.11+ and Icarus Verilog. Each command needs a new output directory.

```sh
python3 -B -m examples.build7.buses.run --out build/buses
python3 -B -m examples.build7.buses.run --schedule all --out build/buses-all
```

The first command requires the three responses to drive low together in
both successful rounds. The second repeats the aligned case and shifts
the bus starts independently in five more schedules. All schedules require
overlapping transactions. Each starts from reset with the same four images.

The [runner](run.py) checks the four word counts and SHA-256 hashes before
simulation. It reuses the [host schedules](../../build6/advanced/timing/schedule.py)
and [pin decoder](../../build6/advanced/timing/audit.py) from the 40 MHz four-engine
design. Their 25 ns time unit describes the original host stimulus. The simulated chip
runs on a separate 20 ns clock. CAN and LIN delays were retuned for that
clock. The SMBus image is unchanged.

Inspect `summary.json` for the request bytes, checksums, reply decisions
and overlap intervals. Each case records the controller stimulus and the
actual host, output and output-enable changes in picoseconds. To decode
the aligned capture again, run

```sh
python3 -B -m examples.build6.advanced.timing.audit build/buses/case0/events.csv --require-drive
```

For a functional gate simulation, add `--netlist "$NETLIST" --cells "$CELLS"`
to either runner command. Supply the logical routed netlist and the IHP
standard-cell Verilog directory. These commands use no propagation delays.
