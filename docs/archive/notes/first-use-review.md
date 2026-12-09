# A fresh-checkout walkthrough

Two AI agents started from fresh HTTPS clones at `5cfd714`, with no inherited
conversation and without inspecting earlier local project outputs. One followed the
documented recipe workflow; the other followed the no-Docker inspection path.
The workflow worked. Its one observed blocker was a stopped local Docker
engine, and the launcher hid the useful connection error behind a subprocess
message. We repaired that diagnostic and clarified the setup instructions.

This is a same-Mac AI walkthrough, not a human usability study. GitHub access,
Python and Docker Desktop were already installed. The trial did not test
first-time account authorization or installation on another computer.

## What the developer tried

The agent read the README, recipe quickstart and portable-runtime guide. It
first copied the supplied commands, then chose its own supported recipe and
predicted the results before executing it.

| Check | Observed result |
| --- | --- |
| First documented command, Docker stopped | Exit 2, incomplete execution; failed output preserved. |
| Start Docker, rebuild the small runtime, run the supplied recipe | Exit 0; 64-word image, 120/120 histories pass. |
| Documented one-word `0000` candidate | Exit 1; all 120 histories fail, no `qualified.hex`. |
| New recipe on engine 1 with nondefault pins | Exit 0; 57-word image, 120/120 pass. |
| Original firmware checked against that new recipe | Exit 1; 78 fail and 42 pass, no `qualified.hex`. |
| Original recipe and firmware on engine 1 with the same new pins | Exit 0; 120/120 pass, unchanged firmware bytes. |

The agent chose address `0x52`, pointer `0x2a`, the first returned byte and
falling data edge 5, using engine 1, map `[6,1,4,3]` and writable mask `4`.
The incompatible program's 42 passes were histories expecting no event.
Its other 78 histories expected an event and received none. The relocation
control confirmed that changing engines and routes did not cause the rejection.

The first successful command rebuilt the pinned package-install layer with
`--no-cache --pull`; the immutable Debian base-image layer remained cached.
Later runs reused that newly built image. All five completed runs retained
their 120 raw pin traces and confirmed container cleanup. No new Linux kernel
or full reviewer runtime was built.

## What needed clarification

- **Docker readiness:** the launcher now preserves the daemon's error and
  explains how to start the local engine, check the Server section of
  `docker version`, and retry in a new output directory.
- **Python selection:** the portable guide explicitly separates its Python
  3.9+ requirement from the larger workflows' 3.10+ requirement. The inspection
  guide asks readers to check which interpreter `python3` selects.
- **Output paths:** the portable guide points directly to its receipt and
  per-case report, and distinguishes its directory layout from the larger runner.
- **Partial passes:** the guide explains why some histories can pass for an
  incompatible program. Qualification still requires all 120.

The diagnostic repair is committed at `abc6427`. A clean local clone of that
commit repeated the good and bad examples using the trial's runtime. Both
firmware images and all **240 raw trace pairs** matched the original runs.
All **15 launcher tests** passed. A controlled absent local socket returned
exit 2 with the new instructions; the live Docker engine was not stopped.
The initial synthetic socket path was too long, and a later check expected
different Docker error wording. Those harness attempts and their corrections
are retained separately from the product's outcomes.

## What the reviewer could inspect

The second fresh clone downloaded the correct 80 MB release asset and verified
the index's 45 artifacts and 317 retained source files. Restoration checked
all 4,607 baseline archive members and re-audited its eight chapters. The
later recovery packet re-audited both cases and all 22 controls. These checks
did not boot Linux or execute a simulator.

The documented `open` command opened the report. All eight chapter targets and
the recipe report/trace links existed. Browser automation rejected local
`file://` inspection, so this trial checked the HTML and embedded data
statically; it did not verify visual rendering or interactive controls. The
default Python 3.9.6 was below the inspection guide's stated prerequisite;
the checks also passed with an already-installed Python 3.13.5.

## Retained evidence

The [result record](../../../results/first_use_review.json) identifies both trial
sources, all seven completed qualifications, the original blocker, the repair
and the evidence archive (`results/first_use_evidence.tar.gz`, not included). The archive
contains the agents' unchanged reports, predictions, commands, build logs,
receipts, source snapshots and raw observations. Generated simulator products
are omitted by hash; no raw recipe observations are omitted.

The [restoration receipt](../../../results/first_use_verification.json) checks the
archive inventory and repeats all seven independent recipe audits, reproducing
the saved reports exactly. This is an additional supplement: the Buscraft
circuit, compiler, qualification histories and frozen engineering ZIP are
unchanged. It adds no SDF, physical or manufactured-silicon result.
