# Reset-specific timing supplement

This supplements the isolated candidate's fresh physical flow. It reads the
actual final netlist, extracted interconnect and final SDC without changing
constraints. The two-stage identity is checked against mapped output nets.
Each of the three actual CMOS5L corners is analyzed in the pinned ARM64 image.

```sh
.venv/bin/python experiments/reset_timing_qualification/run.py \
  --run build/reset-physical-02/runs/candidate \
  --output build/reset-timing-NEW
```

Use a fresh output directory. `--libraries-only` inventories reset-pin Liberty
constraints without running STA or requiring a physical run. The runner saves
its own source, generated Tcl, commands, input digests, reports and log hashes.
It uses no network, hardware access, constraints waiver or modified PDK.

`--completed-views` permits analysis of completed post-route views recorded in
the Magic DRC input state while the remaining layout checks run. The report
labels that scope explicitly. The candidate input is bound to the fresh-flow
preparation record; its netlist, SDC and SPEF must later match the final export
byte for byte before carrying the results forward. That mode does not claim
the full flow or DRC has passed.

The supplement reports recovery/removal for raw reset, the interstage path,
the second stage's release paths, pulse-width checks and timing coverage.
It also explicitly searches register-output to register-data paths and paths
from all seven program-counter outputs. The pinned flow's register-to-register
summary first chooses an overall worst path per endpoint and then filters by
path kind; an input-launched worst path can hide the register-launched path to
the same endpoint in that summary. The explicit searches avoid using that
summary as a comprehensive core-timing measurement.
Explicit per-stage reset and interstage paths must be found and have nonnegative
reported slack; missing reports do not count as passes. OpenSTA's
[command documentation](https://opensta.readthedocs.io/en/latest/Commands/)
distinguishes recovery/removal, pulse-width and setup/hold checks. The installed
2.7.0 command interface is used here rather than assuming newer options exist.

The existing block SDC assigns `rst_n` a clock-related 10 ns input delay. Those
STA results apply to that assumption, not arbitrary asynchronous release phase.
No fictitious reset clock is added to make a nonperiodic pulse appear analyzed.
Liberty reset pulse-width/recovery/removal tables are inventoried separately:
their extrema are characterized cell constraints, not measured board pulse
widths, pad timing limits or complete external startup specifications. In
particular, clock pulse-width reports alone do not verify the SDK reset pulse.

The pipeline structure and actual routed placement must be reviewed alongside
these reports. STA does not measure metastability probability or certify
manufactured silicon. The documented controlled startup remains available;
physical operation and final shuttle integration are separate evidence.
