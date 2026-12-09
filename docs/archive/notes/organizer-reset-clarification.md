# Organizer clarification and reset follow-up

Recorded September 28, 2026 (America/Los_Angeles), after the user supplied a
screenshot of the competition team's reply. This supplements the September 28
[competition audit](../reviews/competition-readiness.md); it does not replace its recorded
test results, source identities or release status.

## What the reply establishes

The reply accepts a documented, controller-managed startup sequence such as
ours. It explains that the demo board SDK supports direct reset control and
stopping/stepping the project clock. It recommends compatibility with the
default SDK reset when practical, mentioning asynchronous reset assertion as
one example, to make the chip easier for others to use. Either approach must
have its sequence documented in the README.

It identifies the current CMOS5L template, standard Tiny Tapeout demo board and
Tiny Tapeout MicroPython SDK as the planning references. Specific shuttle
details will follow in a blog update when confirmed. It does not identify an
exact board revision, SDK commit or manufactured shuttle interface.

This closes the policy question about permitting the controlled sequence.
Default-SDK reset compatibility is a recommended usability improvement, not a
new mandatory condition in this reply. It does not establish a selection
decision, novelty judgment, successful physical operation or compatibility with
every SDK configuration.

The existing [README](../../../README.md), [startup contract](asic-reset-interface.md)
and [explicit helper](../../../demo/asic-startup/README.md) document the current
sequence. Their electrical and ownership conditions still apply.

## Evidence provenance

Source: user-supplied screenshot displaying a reply from “Asic Competition,”
signed “Ben.” The screenshot does not show a message date or full email
headers. We have not independently fetched or authenticated the mailbox.
The screenshot is not copied into the repository or publication assets.

- Screenshot bytes: 263,517.
- Screenshot SHA-256: `19cc85454823cbb8c10c5f380b79118be686449644a40de3c14d17697114cdbf`.
- This document paraphrases the supplied reply; it is not a newly published rule.

The [public brief](https://blog.janestreet.com/protocol-emulator-asic-competition/)
was also checked during this follow-up. It still links the CMOS5L template and
does not yet publish an explicit reset requirement or exact final board/SDK
revision. No reply, further question or other external message was sent.

## Engineering decision

Preserve the current production ASIC and its source-bound physical evidence.
Evaluate default-reset compatibility in a separate
[reset experiment](../../../experiments/reset_compat/README.md). The candidate should
remember a reset pulse that occurs wholly while the clock is stopped, keep
outputs inactive after external reset is released, and give the synchronous
core enough clock edges to initialize before permitting host transactions.

A small asynchronous-assertion/synchronous-release reset qualifier is the
candidate under test. The core remains synchronously reset. This is a design
hypothesis, not a claim that RTL simulation proves asynchronous timing safe.
The experiment must distinguish reset's program invalidation from enable's
existing program-retention behavior.

Reset compatibility alone does not establish controller pin ownership. REQ,
command and data must still be held at zero during startup, with the documented
directions and checked request/ACK transport before loading or starting a
program. The candidate adds reset-release clock latency that must be explicit
in its eventual host contract.

The immediate experiment compares the frozen baseline and candidate through
public pins from known running and paused states, with an intentionally faulty
reset-capture control. It tests the stopped-clock pulse, release with no clock,
repeated resets, reload and enable-only recovery. Existing evidence and
unrelated work remain unchanged.

Promotion would require the affected protocol/loader and FPGA-wrapper
regressions, mapped-cell review, reset recovery/removal and pulse-width checks, reset/clock distribution
review, and a fresh full physical flow including timing and official prechecks.
The baseline's passing physical results cannot be assigned to a changed RTL
candidate. The actual shuttle details must still be checked when published.

The FPGA wrapper instantiates the production top, so a later promotion there
would add reset-release latency after its existing qualification. Its current
passing tests and bitstream would not automatically apply to that revision.

The optional FPGA/Pico experiment has its own reset wrapper and is not changed
by this investigation. No purchase or hardware access is part of this follow-up.

## First bounded result

The [result record](../../../results/reset_compatibility.json) binds the new experiment
to its source hashes and the unchanged production baseline. The run at
`build/reset-compat-01/report.json` passed all five required outcomes:

- The candidate passes 24 scenarios and 898 public-pin checks, including the
  interrupted loader request and staged-byte discard.
- The common stopped-clock test passes for the candidate (two cases, 42 checks).
  The baseline and a deliberately synchronous-only qualifier both fail the
  required `DEFAULT_SDK_STOPPED_CLOCK_RESET_REQUIRED` obligation from known
  active state. Their failures are expected controls, not candidate failures.
- The unmodified controlled-reset bench still passes on the baseline:
  21 scenarios and 813 checks.

Generic Yosys synthesis adds two asynchronous-reset flip-flops and one AND
gate. These are generic cells, not a target-mapped area or routed timing result.
Independent review confirmed the two-stage structure, reset connections,
unchanged core/enable path, evidence hashes and specific control failures.

This supports continuing with the candidate through the promotion checks above.
It does not promote the candidate. Production sources, the existing physical
build, FPGA/Pico sources, historical results and unrelated work remain unchanged.

## Subsequent qualification

The [broader qualification](reset-qualification-review.md) now passes protocol,
native EEPROM, FPGA, mapped reset, reset-specific timing, fresh physical-flow
and all nine unmodified official prechecks on the exact candidate. Its separate
[source-bound record](../../../results/reset_qualification.json) preserves the earlier
baseline and binds the tested views to the final export. Production adoption
must carry the active tests, startup contract and reviewer workflow together;
the initial feasibility record above remains historical.
