# A small recipe-adaptation pilot

2026-10-04. Freeze this plan and [the four tasks](adaptation_tasks.json) before
running task simulations or dispatching operators. The goal is a usable front
door for requesting and qualifying a new trigger recipe. The study asks whether
the CLI prevents adaptation mistakes compared with a capable Python API. It
does not test a new verification algorithm, another ASIC, physical hardware or
human productivity.

## Why this is worth implementing even if the comparison ties

The existing repaired compiler accepts parameter combinations beyond the two
recipes in its earlier dynamic qualification. A developer should be able to
request a different recipe and receive loadable words, actual pin observations
and an independently checked receipt for that request, with clear limits.
This adds reusable per-request qualification rather than assuming that an old
example qualifies every newly compiled image.

The honest product claim after passing execution is: a developer can specify a
supported register-read trigger and obtain a reproducible, self-checking
regression packet without changing the frozen demonstration sources. The
separate comparative claim requires better operator outcomes; merely packaging
the same engine does not establish it. A ceiling tie is plausible because all
four tasks have explicit requirements and both interfaces share the machinery.

## Frozen tasks and source grounding

Four tasks cover pointer high-bit handling, first and second data bytes,
first and eighth falling data edges, address boundaries and wire-byte address
conversion. Every required convention is disclosed. Pointer and address values
are ordinary protocol data, not hidden test answers. The deterministic expected
recipes are coordinator acceptance data derived from the visible requirements.

T1 and T2 use addresses and a register pointer from the
[official Bosch BME280 datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf),
cover revision 1.24, February 2024. Section 6.2 assigns seven-bit addresses
`0x76` and `0x77` according to SDO. Section 5.4.7 and Table 29 place pressure
output at `0xf7` onward. Section 6.2.2 describes the pointer-write and subsequent
read sequence. We choose its repeated-START form. These references ground a
generic bus-trigger example only. No BME280 sensor model, native BME280 driver,
physical connection, measured pressure or full-device compatibility is tested.
T3 and T4 are explicitly synthetic register reads.

The four tasks cover selected values, not the whole input space. Their public
parameter domain is address 8 through 119, pointer 0 through 255, data-byte
index 0 or 1, and falling-edge index 1 through 8; the event is a rising output
on pin 2. Acceptance of a value by the parser does not qualify it at every bus
timing or for every legal traffic history. Each successful packet must state
the actual finite matrix it tested.

## Equal facilities and the intended comparison

Use two fresh AI operators, one per interface, with the same model/settings and
no inherited project discussion. Each receives the same four visible tasks,
complete semantic conventions, source grounding, public documentation and
working source tree. Run T1, T2, T3 and T4 in that fixed order in both arms.
Give them a normal environment without existing outputs for these tasks.

The baseline uses the new public Python qualification API. It receives exactly
the same compiler, qualification engine, simulator, wire auditor, documentation,
recipes and errors as the treatment. It may use normal Python helpers, scripts
and wrappers, including a short reusable command wrapper. The treatment uses
the documented CLI front door. Both may inspect public source and use help before first submission, and
compile recipes and respond to their own actual tool feedback after both
first-submission files have been recorded. Do not remove
shared helpers, withhold required semantics, force a weaker compiler or prohibit
ordinary baseline automation.

Before dispatch, record the exact source revision or per-file source manifest,
runtime identity, task and plan hashes, generated instruction packets, operator
settings and documented API/CLI entry points in an external run declaration.
The API and CLI must be fully implemented and frozen before either operator
starts. The declaration records their real signatures; this plan intentionally
does not invent an unfinished function signature. Any substantive interface,
firmware or scoring change after dispatch creates a new labeled experiment;
it cannot replace this pilot's results.

Participant packets omit coordinator fields `expected_recipe`,
`expected_wire_address_bytes` and `coverage_tags`. They retain every task
requirement, the supported domain, the address conversion formula and source
facts. Operators are instructed not to inspect coordinator acceptance files or
another operator's outputs. On a shared filesystem that is an instruction,
not a security boundary; any access violation must be disclosed.

## First submissions, feedback and repair rounds

Each operator writes all four exact requested recipes to one `first.json`
before any task-specific compile, parser validation, simulation or qualification
check. The structure is `{"schema":"recipe-adaptation-first-v1","arm":"api" or
"cli","submissions":[{"task_id":"T1","recipe":{...}}, ...]}` with T1 through
T4 exactly once and only the four public integer recipe fields. Documentation,
source reading and CLI help are allowed before this commitment. Each operator
records the file SHA-256 and UTC timestamp and sends its path and hash to the
coordinator, then waits. The coordinator preserves both first files and hashes
before releasing either operator to task-specific checks. This is an immutable
file commitment, not a Git commit in the shared source tree.

The first recipe is retained even if later parameter validation rejects it
before simulation. Record every qualification request and result rather than
keeping only the final successful directory. Never rewrite `first.json` to
match a repaired request. If the first-submission boundary cannot be
established, do not claim a first-pass score for that task.

Score the four public recipe fields independently against the task declaration:
`address`, `pointer`, `data_byte` and `fall_in_byte`. Require actual integer
values, not booleans, with no additional recipe keys. Rising P2 output and
SDA/SCL ownership are fixed engine obligations, scored by raw-pin qualification
rather than supplied as recipe fields. A qualified receipt for a different recipe does not pass
the requested task. The scorer also checks that the delivered artifact binds
the submitted recipe, firmware and raw evidence and that its independent audit
accepts the full declared qualification family.

Allow at most two submitted recipe repairs after the first committed recipe for each
task, using only that operator's tool feedback. Preserve all attempts and
report an unresolved task after the third request. An infrastructure failure
is retained separately; retrying the identical request after that failure is
not a recipe repair or evidence of a firmware failure. Do not silently discard
the attempt or substitute a different task. Do not provide coaching from the
other arm or inspect/score one arm to tune the other arm's instructions.

## Measures and stopping rule

The primary measures are:

1. Number of first submitted recipes that exactly satisfy the requested
   semantics, out of four per operator.
2. Number of recipe repair rounds, with unresolved tasks reported explicitly.

Also report successful audited task packets, parser refusals, qualification
failures and infrastructure failures separately. Command count, source lines,
wall time and the one-command appearance of the CLI do not establish an
advantage: the API can be wrapped, simulator work is shared, and this pilot
does not control operator speed or system load.

A favorable pilot pattern requires more first-request-correct recipes for the
CLI, no fewer finally qualified requested tasks, and no more repair rounds.
If both operators obtain four correct first recipes and four audited packets,
record a tie. A treatment error, unresolved task or equally successful capable
baseline weakens or defeats the claimed benefit for these tasks. Do not change
tasks, drop difficult cases, replace operators or add a new favorable metric
after inspecting results. Any genuinely inconclusive infrastructure problem
remains inconclusive until repaired in a separately labeled rerun.

Eight operator-task outcomes from two AI operators are a small engineering
pilot. Even a favorable pattern cannot establish statistical superiority,
human productivity, an advantage over Tempo or Loom, general debugging speed,
an original algorithm or a competition selection probability. Identical
underlying machinery makes a tie likely; keep the useful front door and its
correctness evidence if that occurs. No further comparative expansion is
required to preserve that product improvement.

## Separate engineering controls

Before operators run, the coordinator may perform syntax, parser and scorer
unit checks and verify both documented entry points on a non-task smoke recipe.
Record those checks separately. Do not simulate the four acceptance recipes
and then choose favorable ones. Preserve the existing compiler and production
RTL; fixes prompted by these tasks require retained failed evidence and fresh
source identities.

The qualification engine's negative controls are engineering evidence rather
than operator missions: refuse invalid parameters, detect a requested-recipe
identity mismatch, and reject altered event observations. Test neither arm with
secret semantics, fabricated simulator success, special injected participant
errors or deliberately weakened baseline facilities.
