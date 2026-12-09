# Fresh recipe checks in the consolidated reviewer

The consolidated reviewer now regenerates the recipe-checker chapter inside its
existing offline, read-only simulation container. The entry point is:

```sh
python3 experiments/recipe_preflight/reviewer.py \
  --output /work/build/reviewer-output/result/recipe-preflight
```

This is an internal chapter command. Use `demo/reviewer/run.sh` for the complete
host-side reviewer workflow and dependency setup. The chapter obtains the actual
container/image inspection records from its parent result directory and retains
them with its evidence. It never launches nested Docker or reads earlier
simulation reports.

## What is reproduced

The unchanged checker runs eight candidates through 120 fresh public-loader RTL
histories each:

| Candidate | Intended purpose | Required outcome |
| --- | --- | --- |
| T1–T4 | Published address, pointer, byte and edge adaptations | All four qualify |
| MCP calibration | Current repaired trigger at address `0x20`, pointer `0x0e`, byte 1, edge 3 | Qualifies |
| External repaired HEX | Check the exact calibration program supplied as a file | Qualifies with identical instruction bytes |
| Original short-read program | Preserve the previously identified transaction-lifetime defect | Rejected; 24 histories fail |
| Wrong-pointer HEX | Deliberately compile for pointer `0x0f`, request `0x0e` | Rejected; 66 histories fail |

There are 960 simulated histories across eight candidates. Six candidates pass
all 120 histories. The two negative candidates contain 240 histories; their 90
failing histories are expected control results and remain visible. A rejected
candidate retains its HEX and raw traces but receives no `qualified.hex`.

The chapter does not change the production RTL, repaired compiler, independent
wire oracle, traffic fixtures or frozen adaptation-task requirements. T1 and T2
use BME280 address/register-read structure; the checker does not emulate the
sensor. T3 and T4 are synthetic boundary configurations.

The earlier AI interface comparison remains historical: both the command and a
capable Python script produced four correct first requests with zero repairs.
This chapter repeats the published recipes as regressions. It does not rerun the
AI trial or claim new operator-performance evidence.

## Independent acceptance and presentation

`experiments/recipe_preflight/reviewer_audit.py` calls the unchanged independent
wire oracle for every packet with a separately specified intended recipe. It
requires the complete matrix, exact candidate controls, actual runtime identity,
read-only source mounts, no network, unchanged source snapshots, recorded
subprocess commands and corresponding exit codes. It rejects missing packets,
substituted recipes or programs, an invalid execution presented as a rejection,
and any qualified HEX issued for a rejected control.

The final `report.json` must equal a fresh independent re-audit. `audit.json`
records the functional/source acceptance before presentation. The generated
`index.html` plots representative raw public-pin traces, links every complete
120-case packet, and is checked against a deterministic render of the recorded
evidence. The viewer receipt binds that render to its source and audit.

Re-audit a retained chapter using its matching source revision:

```sh
python3 experiments/recipe_preflight/reviewer_audit.py \
  build/REVIEWER_RUN/result/recipe-preflight
```

The audit is a source/evidence consistency check, not cryptographic proof that
an untrusted party performed a run. The scope remains bounded ideal digital RTL
simulation: no analog or manufactured-silicon result, arbitrary-traffic guarantee,
human productivity, new verification algorithm, competitive superiority or
selection probability is implied.
