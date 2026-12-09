# SDF simulator capability check

This short probe documents why the available local Icarus simulator cannot
provide full SDF timing verification. It is not an ASIC test or a timing pass.
No PDK source is copied or modified.

```sh
.venv/bin/python experiments/sdf_feasibility/run.py \
  --output build/sdf-capability-01
```

Use a fresh numbered directory for every attempt. The runner refuses existing
outputs, hashes its sources, models and simulator tools, preserves raw logs,
and checks the sources remain unchanged. It neither downloads tools nor accesses
hardware. `expected_simulator_limitation_confirmed` means precisely that the
known simulator limitation was reproduced; `full_sdf_validated` remains false.

The unchanged PDK buffer and flip-flop should show the synthetic SDF's 3 ns
buffer delay and 2 ns clock-to-Q delay. A deliberate 1 ns setup interval violates
the synthetic 10 ns requirement. Icarus reports `TIMINGCHECK not supported` and
does not signal that violation. Observing propagation delays therefore cannot
be treated as validating setup, hold, recovery, removal or pulse-width checks.

The exact local model hashes are:

| File | SHA-256 |
| --- | --- |
| `sg13cmos5l_stdcell.v` | `b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2` |
| `sg13cmos5l_udp.v` | `5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055` |

They reside in the saved
`build/physical-closure-tools/pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/`
directory. Their Apache-2.0 notices remain in those original files.

Historical discovery evidence is preserved in
`build/sdf-feasibility-01/report.json`, SHA-256
`9755d612e86b9f79643c40f92a2d61462d01fcad1092a133a178a901f70120f3`.
Do not rerun its exploratory `reproduce.py` in that frozen directory; it overwrites
historical output. Use this fresh-directory runner instead. The historical
corrected whole-netlist probe timed out: it did not complete a full ASIC SDF run.
This runner intentionally tests only two cell paths and does not retry that run.

Extracted multi-corner static timing analysis and functional mapped-netlist
simulation remain separate evidence. Full dynamic timing verification would
require a timing-check-capable simulator and confirmed annotation coverage.
