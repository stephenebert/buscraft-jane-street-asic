# Routed replay of recovering checksum firmware

This compares fresh RTL and functional gate executions of the combined SPI
checksum/recovery program, while the second engine runs UART. It uses the final
netlist from the qualified 40 MHz candidate and its unmodified cell models.
There are no SDF delays, physical board measurements or hardware changes.

The [plan](plan.json) is a bounded 40 MHz study, separate from the earlier full
34-configuration RTL matrix:

- Three full interruption suites on engine 0 at phase 1 ns, one per algorithm.
- Three representative suites on engine 1 at phase 13 ns.
- The nine-byte literal vector for each algorithm and length 255 for CRC-8/MAXIM.
- Four deliberately incorrect firmware controls.

Each of the 14 configurations has fresh RTL and gate runs, both busy and with
an isolated UART reference: 56 simulations. The full interruption suite covers
every bit of a four-byte request and its reply, CRC processing boundaries and
four selected-clock stalls. Engine 1 and the maximum-length case have narrower
coverage, as declared in the plan. This does not repeat 20 MHz or the full
algorithm/length/engine/phase cross product on gates.

Use the retained qualified netlist and model snapshots with native Icarus:

```sh
python3 -B experiments/checksum_recovery_routed/run.py \
  --iverilog /absolute/path/to/iverilog --vvp /absolute/path/to/vvp \
  --netlist build/hardware-margin-routed-40mhz-02/sources/09-tt_um_stephen_ebert_flex.nl.v \
  --cell-model build/hardware-margin-routed-40mhz-02/sources/10-sg13cmos5l_stdcell.v \
  --cell-model build/hardware-margin-routed-40mhz-02/sources/11-sg13cmos5l_udp.v \
  --physical-audit build/hardware-margin-audit-02/audit.json \
  --jobs 4 --output build/checksum-routed-fresh
```

The netlist, cell models and physical audit are external evidence inputs.
A fresh clone does not contain these ignored local files. The runner requires
their exact qualified hashes and copies them into the new output directory;
it does not download dependencies or launch hosted jobs. `--jobs` accepts 1
through 4 local workers. Gate simulation is substantially slower than RTL.
`--quick` runs a smaller integration check, never the complete declared study.

Both implementations execute from one captured source tree with the same
program images, public-port loader procedure, fixture and external stimuli.
The unchanged behavioral observer independently checks each correct program
and each intended firmware failure. Clock edges and actual host requests are
recorded, including the explicit selected-engine restart after watchdog expiry.

The comparison requires identical driven public states and timestamps across
the complete capture. It ignores only output-latch values on disabled pins
and consecutive unchanged records. Output enables, resolved inputs, status,
host commands and every driven pin remain exact. UART also has to match its
isolated reference throughout each capture.

The original source, qualified physical files and earlier results remain
unchanged. The output retains source/physical hashes, actual compile commands,
programs, launch records, stimuli, raw traces, elapsed times and audit results.
An existing output directory cannot be reused. Any unsuccessful observation
remains separate from a later corrected run.
