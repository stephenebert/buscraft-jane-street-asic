# Identity candidate: RTL and final routed gate regressions pass

The candidate core 99caff / loader 6767da / top 5b23fa passes all 11 existing
cocotb tests at 25,000 ps, in both RTL and the final exported routed netlist:
the default six submission/routing/byte-ISA tests plus five boundary cases.
No test, fixture, Makefile, clock helper or acceptance assertion was changed.
The runner verifies their bytes against starting revision 9c9ca33 before copying.

The [qualification record](../identity_physical/qualification_receipt.json)
lists the gate regression and comparison hashes. The two detailed receipts
remain in the engineering workspace. `gate_receipt.json` binds the final netlist
`656710879ddec533854adedc08bdba80c3f0ff79e4cbef399f67e1408dad4de2`, candidate
sources, physical preparation/completion, functional cell models, commands,
source snapshots, exact test names, XML results and independent comparisons.
`rtl_receipt.json` retains the RTL reference. The cached ARM64
reviewer runtime is pinned by full image digest and ran with no network/pulls.
No dependency installation or hosted job was involved.

The gate supplement also passed the unchanged public identity testbench:
14 cases, 88,735 checks, 1,284 address reads/checks, 24,895 peer-cycle comparisons,
and 19 independently decoded A5 UART frames. The deliberately corrupted load
was rejected at engine 1/address 73. Two representative eight-read sequences
passed: cyclic healthy/fault/recovery and finite hold-last, each with an isolated
peer comparison proving identical UART output and enable transitions. This is
16 gate reply frames on engine 0, separate from the full 89-run RTL matrix.

The independent retained-observation comparison passed:

* All eight public ports match RTL after timestamp delta changes settle:
  39,436 changed-state groups for the default suite and 73,052 for boundaries,
  including exact timestamps (112,488 groups total).
* The identity UART sample matches the RTL file byte for byte. The checker
  also verifies the RTL file's recorded hash.
* The identical-stimulus hold-last public CSV is byte-identical to RTL. The cyclic
  gate words equal the first eight completed RTL replies; that RTL transport
  schedule additionally includes aborts, so its whole trace is not compared.
* Changing one public output vector in a copied gate VCD is rejected.

The first comparison attempt matched both VCDs, then failed on an artifact-path
assumption: the retained identity packet flattens `positive/uart-bits.txt` to
`uart-bits.txt`. `comparison-01` is preserved. Corrected packet-path handling
validates the file hashes in the packet. `comparison-02` passes on unchanged raw
observations. No simulations were repeated and no acceptance was weakened.

Raw evidence is retained under ignored `evidence/`; existing output directories
are refused and failed attempts remain. Main result paths are:

* `evidence/handoff-01/gate-regression/result.json`
* `evidence/handoff-01/gate-controls/result.json`
* `evidence/comparison-02/result.json`

These are functional final-netlist checks with functional cell models, without
SDF. They make no analog, electrical, propagation-delay or silicon claim. Routed
STA, physical checks and official precheck have separate acceptance and evidence.

## Reproduce

```sh
python3 -B experiments/identity_regression/run.py \
  --output build/identity-regression-rtl-new
```

The runner finds `docker` on `PATH` and uses its active context; `--docker`
and `--socket` select an explicit executable and local Unix socket. Source ZIPs
are supported: the unchanged test files are checked against their pinned
baseline hashes. For gates, supply `--netlist`, `--netlist-sha256`, `--physical`,
and `--pdk` (or set `PDK_ROOT`) to the same runner. `replay_controls.py` accepts those arguments for the public identity and
bounded sequence supplement. `compare.py` independently compares retained RTL
and gate observations; its exact executed inputs are recorded in the receipt.

## Completed one-shot handoff

The detached worker launched as PID 53857 waited for successful CAD completion,
verified deferred-source/candidate/preparation hashes, then ran each gate suite
once. Its final status is **passed**, with zero gate simulation retries.
`evidence/handoff-01/status.json` is the authoritative terminal status;
`launch.json`, `worker.log`, a copy of `monitor-source.py` and the list of
source hashes remain beside it. `handoff_receipt.json` preserves the earlier waiting checkpoint
and is superseded for completion by `gate_receipt.json`.

The historical launch was:

```sh
python3 -B experiments/identity_regression/handoff.py \
  --physical build/bringup-candidate-20261030-01/physical-full-01 \
  --output experiments/identity_regression/evidence/handoff-01
```

That output already exists; do not launch a duplicate. Physical-flow and official
precheck monitoring are separately owned by the physical experiment.
