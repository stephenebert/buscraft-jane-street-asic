# Automatic reduction of a known I2C firmware regression

The completed pilot reduces the actual, unpadded short-read failure from
81 clocked bits to 45. Both search orders produce the same legal history:
one target byte, controller NACK/STOP, then an unrelated NACKed address probe.
The retained original 61-word firmware incorrectly emits an event on that probe;
the existing 64-word repair stays quiet. The final history is one-minimal under
the three declared operations. All three smaller neighbors pass independently.

Read the [evidence review](../../docs/archive/notes/witness-reduction-review.md) and
[machine-readable result](../../results/witness_reduction.json).

## Reproduce in the development workspace

Requirements: Python 3.9+, local Docker Desktop Unix socket
`~/.docker/run/docker.sock`, and the already installed Linux ARM64 image
`sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f`.
Every simulation runs with network access disabled. The runner does not install
or pull a runtime. The current scripts and packet have not been validated on
another platform or a fresh machine without that image.

From the project root, use new output names so prior evidence is preserved:

```sh
python3 -B experiments/witness_reduction/reduce.py --algorithm ordinary --output build/witness-reduction-ordinary-02
python3 -B experiments/witness_reduction/audit.py --run build/witness-reduction-ordinary-02 --output build/witness-reduction-audit-02/ordinary.json
python3 -B experiments/witness_reduction/reduce.py --algorithm event_priority --output build/witness-reduction-event-02
python3 -B experiments/witness_reduction/audit.py --run build/witness-reduction-event-02 --output build/witness-reduction-audit-02/event_priority.json
```

`result.json` is the audited reduction result. `requests.jsonl` records every
candidate, rejected attempt, cache hit and real replay. Each actual replay keeps
its source binding, loaded HEX, generated bench, commands, logs, raw public-pin
CSV and classification. Infrastructure errors stop the run. Invalid waveforms
cannot be accepted as reduced failures.

## Reviewer packet

The packet and its validation receipt remain in the engineering workspace.
The README inside `build/witness-reduction-reviewer-01.tar.gz` explains the
runtime requirement and `./reproduce.sh` command. A copied-source rerun from
`/tmp` completed both reductions and independent audits, adding 17 actual
simulations to the original 17. The archive was extracted and all 364 listed
inputs verified. The receipt is `build/witness-reduction-packet-validation-01.json`. The simulator image is not included in the archive.

`package.py --output build/witness-reduction-reviewer-02` can make another
packet from the same two accepted original executions. It verifies the audit
bindings, final witness, and identical source snapshots before copying them.
It deliberately leaves the existing full reviewer release intact.

## What this contributes

The ordinary structure-aware reducer needed 10 uncached search replays; the
event-priority ordering needed 5. Both then reused four cached checks for final
certification and executed one repaired replay. These are complete recorded
counts for a single known development seed. Search order was designed with
this defect known, and elapsed times include uncontrolled runtime warming.

This adds automated reduction and a replayable regression handoff. Delta
debugging and grammar-aware shrinking are established techniques. The pilot
does not establish a novel reduction algorithm, automatic discovery, general
performance superiority, or superiority over Loom. The original defect was
found by source review; its earlier and broader repair evidence remains in the
[transaction-lifetime experiment](../transaction_lifetime/README.md).

The fixture supplies resolved I2C line levels. It does not execute a native
driver or physical chip. Native driver verification belongs to the separate
84-case gate within the previous 220-case repair study.
