# Transaction lifetime failure and firmware repair

Read the [review](../../docs/archive/notes/transaction-lifetime-review.md), the original
[failure plan](plan.json) and separately frozen [repair plan](repair-plan.json).
This is source-guided discovery and directed regression, not automatic discovery
or a new verification algorithm. Original sources and results stay intact.

`run.py` compares unchanged original firmware on our ASIC and pinned Tempo RTL.
`program.py` is a separate repair candidate for data-byte indices zero and one.
`repair_run.py` qualifies that candidate on the unchanged ASIC, including the
existing native Linux handler excerpts. None of these changes production RTL.

## Local prerequisites

Run from the repository root. Docker Desktop must already provide the local
Unix socket and pinned Linux ARM64 runtime
`sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f`.
The original comparison uses the previously pinned Tempo cache at
`build/competitor-feasibility-01/tempo`; source hashes are checked before use.
The native gate uses the hash-checked Linux/GPL cache at
`build/application-search-20261002`. Runs are local, offline and CPU-only.

These are local reproduction commands with existing caches, not a claim that
a fresh external reviewer package has been prepared for this addition. Each
output must be new; choose new names for subsequent reproductions.

## Reproduce the original failure

```sh
python3 experiments/transaction_lifetime/run.py \
  --output build/transaction-lifetime-repro-01
python3 experiments/transaction_lifetime/audit.py \
  build/transaction-lifetime-repro-01 \
  --output build/transaction-lifetime-audit-repro-01/audit.json
```

An accepted evidence audit deliberately reports `requirements_passed: false`
for this original experiment. That is the retained functional failure, not a
crashed simulation. Our original firmware fails two cases; Tempo passes four.

## Reproduce the repair gates

```sh
python3 experiments/transaction_lifetime/repair_run.py --stage qualification \
  --output build/transaction-lifetime-repair-qual-repro-01
python3 experiments/transaction_lifetime/repair_audit.py qualification \
  build/transaction-lifetime-repair-qual-repro-01 \
  --output build/transaction-lifetime-repair-audit-repro-01/qualification.json

python3 experiments/transaction_lifetime/repair_run.py --stage lifetime \
  --output build/transaction-lifetime-repair-lifetime-repro-01
python3 experiments/transaction_lifetime/repair_audit.py lifetime \
  build/transaction-lifetime-repair-lifetime-repro-01 \
  --output build/transaction-lifetime-repair-audit-repro-01/lifetime.json

python3 experiments/transaction_lifetime/repair_run.py --stage native \
  --output build/transaction-lifetime-repair-native-repro-01 \
  --qualification build/transaction-lifetime-repair-qual-repro-01 \
  --qualification-audit build/transaction-lifetime-repair-audit-repro-01/qualification.json
python3 experiments/transaction_lifetime/repair_audit.py native \
  build/transaction-lifetime-repair-native-repro-01 \
  --output build/transaction-lifetime-repair-audit-repro-01/native.json
```

The native stage requires a passing receipt for the actual newly qualified
firmware. It reuses the unchanged native bench and simulation entry point,
with the exact 64-word candidate supplied in the matrix. The new provenance
wrapper checks this candidate explicitly; the old auditor's accepted-source
list is not modified or passed off as having approved the candidate.

Raw CSVs, loaded words, generated benches, source snapshots and runtime identity
are saved separately from independent functional conclusions. The original
wire audit is reused for qualification. Lifetime checks independently decode
variable-length reads and their termination; native checks reuse the original
wire/native functional core with explicit new-firmware provenance.

The firmware and wire observers are Apache-2.0. `repair_run.py` is GPL-2.0-only
because it integrates the existing native-handler workflow. Linux sources,
unchanged excerpts, shim, executable and GPL notices are retained together.
Pinned Tempo source retains its original license and attribution.

The candidate has not replaced the current reviewer package. The original
failure, repaired behavior and any later packaging qualification must remain
distinguishable.
