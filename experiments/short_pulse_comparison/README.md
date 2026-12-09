# Can another design run the pulse test and UART together?

This comparison tests the reusable short-pulse workload against pinned,
unchanged Tempo RTL. It preserves the frozen engineering release and the original Linux
results. Read the [fixed plan](../../docs/archive/plans/short-pulse-comparison-plan.md) before
the [result](../../docs/archive/notes/short-pulse-comparison-review.md).

Both chips get the same recorded Linux bus traffic, pulse delay/width requests
and repeating `IRQ READY\r\n` UART payload. Each uses its own public loader,
native clock and optimized firmware. No host command occurs after arming.
An independent observer decodes the bus anchor, pulse and UART from public
ports. Each concurrent UART trace must match that chip's isolated reference.

This is **open-loop RTL replay**, not a new Linux execution. The original
1500 us Linux requirement remains unmet; this test does not repair it or infer
what Linux would do when connected to Tempo. There are no SDF delays or new
physical measurements.

## Restore and re-audit

With Python 3.10+ and no simulator or network:

```sh
python3 -B experiments/short_pulse_comparison/evidence.py verify \
  --archive results/short_pulse_comparison_evidence.tar.gz \
  --output build/pulse-comparison-restored-new
```

Use a new directory. Verification checks retained file identities, the frozen
declaration, recording extraction, raw CSV normalization, contracts, all paired
observations and deliberately corrupted copies. It does not rerun the chips.
Hashes establish integrity, not independent signatures. Simulator binaries are
omitted from the packet; raw traces, source snapshots and compile/run logs are
retained.

## Run again

Use a full-history checkout and the local Linux ARM64 runtime documented in
[the clean dependency procedure](../../docs/short-pulse-clean-dependencies.md).
The retained run reuses its immutable runtime; it does not rebuild it or boot
Linux. A kernel volume is unnecessary for this wire-level comparison.

The restored comparison packet above supplies the three original qualified
recordings under `run/input-recordings`. The runner checks each against the
published clean-result hashes before extraction. The original clean packet
can also be independently re-audited:

```sh
python3 -B tools/short_pulse_recipe_evidence.py verify \
  --summary results/short_pulse_clean.json
```

Obtain the exact Tempo source files identified by
[`source-lock.json`](../robust_trigger/source-lock.json), preserving its
`protocol_emulator` directory structure. A restored comparison packet also
contains those five checked source/license files under `run/source/vendor`.
The runner verifies their hashes before loading the native assembler.

```sh
python3 -B experiments/short_pulse_comparison/run.py run \
  --phase measured \
  --recordings build/pulse-comparison-restored-new/run/input-recordings \
  --tempo-root build/pulse-comparison-restored-new/run/source/vendor \
  --image sha256:001a5f02271f00a6b9dc994eac27a76957695e1c2fa6b195137a0df80e32a97e \
  --output build/short-pulse-comparison-new
python3 -B experiments/short_pulse_comparison/audit_run.py \
  --run build/short-pulse-comparison-new
```

The runner refuses existing output directories, resolves only a local Docker
Unix socket and disables container networking. It freezes both programs,
stimuli, contracts, observer, RTL and runtime identity before executing twelve
simulations: three busy and three idle-reference cases per chip. Keep all
failures and the observer's verdict. A failed comparator port is not a win.

Tempo's new comparison firmware uses its own ISA and pinned assembler; its
source and Apache-2.0 license are credited in `tempo_program.py` and retained in
the evidence. These programs are task-specific examples, not claims of either
chip's optimum instruction count, area, power or general capability.
