# Identity/readback physical qualification

The completed candidate passed the full 40 MHz flow, all 28 physical checks,
all nine official prechecks and the routed functional replay. Start with the
[combined qualification receipt](qualification_receipt.json).
The preliminary screen and its observations remain below for provenance.

`run.py` creates a fresh local baseline or candidate run, stopping after mapped
pre-placement STA. It uses the exact qualified 25 ns configuration and cached
offline tools; it does not weaken or change the old qualification runners.

```sh
python3 experiments/identity_physical/run.py run --variant baseline \
  --output build/bringup-candidate-20261030-01/physical-baseline-01
python3 experiments/identity_physical/run.py run --variant candidate \
  --output build/bringup-candidate-20261030-01/physical-candidate-01
python3 experiments/identity_physical/run.py compare \
  --baseline build/bringup-candidate-20261030-01/physical-baseline-01 \
  --candidate build/bringup-candidate-20261030-01/physical-candidate-01 \
  --output build/bringup-candidate-20261030-01/physical-comparison-01.json
```

Default asset/reference/main paths select existing sibling workspaces; command
options allow explicit equivalent cached locations. Reference config and resolved
config hashes are checked against the retained accepted evidence manifest.
Candidate sources must remain unchanged through their run. Comparison rechecks
the retained input and result hashes and reports whether those candidate sources
still match the working tree.

Area is a same-library standard-cell sum. Timing is unplaced three-corner STA,
with idealized connectivity and no extracted routing. Negative pre-placement
slack is expected even for the already qualified baseline. This screen supplies
deltas, never a routed-fit, 40 MHz closure, SDF or board qualification claim.

The separately declared `FULL_PLAN.md` and `full.py` launch the subsequently
authorized complete candidate flow from fresh synthesis. They freeze the tested
candidate screen inputs in a new directory and preserve the old screen:

```sh
python3 experiments/identity_physical/full.py launch \
  --screen build/bringup-candidate-20261030-01/physical-candidate-01 \
  --output build/bringup-candidate-20261030-01/physical-full-01
python3 experiments/identity_physical/full.py collect \
  --output build/bringup-candidate-20261030-01/physical-full-01
python3 experiments/identity_physical/full_audit.py \
  --physical build/bringup-candidate-20261030-01/physical-full-01 \
  --output build/bringup-candidate-20261030-01/physical-full-audit-01
python3 experiments/identity_physical/precheck.py \
  --assets /workspace/protocol-emulator-asic \
  --physical-run build/bringup-candidate-20261030-01/physical-full-01 \
  --output build/bringup-candidate-20261030-01/physical-precheck-01
python3 experiments/identity_physical/precheck.py \
  --output build/bringup-candidate-20261030-01/physical-precheck-01 --execute
```

Preparation of the official precheck can overlap CAD execution; execution waits
for successful final exports. The new adapter changes only candidate identity,
configuration validation and descriptive metadata. All nine copied official
checker cases, requirements, command options and rejection conditions remain
unchanged. `full_audit.py` reuses unchanged existing acceptance helpers for the 28
final metrics, raw timing coverage, exact effective SDC, and the additional 0.5 ns
minimum setup-margin target. A successful CAD exit alone is insufficient.

## Final evidence check

The candidate completed the full flow, all 28 physical checks, all nine official
prechecks and the routed functional tests. See `qualification_receipt.json` for
the result and exact evidence identities. `qualification.py` only reads retained
evidence. It does not start simulations, CAD jobs or retries.

After the individual runs finish, join their results with:

```sh
python3 experiments/identity_physical/qualification.py \
  --physical-root "$PWD/build/bringup-candidate-20261030-01" \
  --gate-root "$PWD/experiments/identity_regression/evidence/handoff-01" \
  --comparison "$PWD/experiments/identity_regression/evidence/comparison-02/result.json" \
  --output "$PWD/build/bringup-candidate-20261030-01/qualification-recheck.json"
```

Choose an unused output filename. This checks the recorded physical, source,
layout, simulator and observation bindings and refuses incomplete or mixed
results. Local raw evidence must be present; this is not a standalone archive
restoration command. The candidate remains separate from main and the frozen
baseline. Gate tests have no SDF, and no board or silicon measurements exist.
