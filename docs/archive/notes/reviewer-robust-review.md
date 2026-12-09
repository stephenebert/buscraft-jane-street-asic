# Recoverable-trigger reviewer handoff

The lead demonstration now uses the existing 61-word program to wait through
the tested distracting bus traffic and reproduce the MCP23017 driver's missed
input. The recorded viewer compares the original handler, the intermediate
repair that retains the mutex, and the complete upstream repair. Production
RTL, the instruction image, historical handler excerpts and peer are unchanged.

The [declared release plan](reviewer-robust-plan.md) separates fresh execution,
independent observation, viewer checks and the routed-circuit supplement.
The exact fresh runtime source is private local commit
`a99187d64d43eeae38cd0bee14f08e91c2047690`. Any later documentation/test-only
packaging commit is identified separately; it does not replace that tested
revision in the evidence.

## Verified application evidence

- Fresh recognition: 112/112 cases passed, including two recipes and
  target-present/absent controls. Raw public-pin CSVs agree with the recorded
  observations and independent I2C decode.
- Fresh native driver gate: 84/84 cases passed, with 336 independently decoded
  register reads and 38,940 recorded public-pin samples. The corrected two
  controller phases remain distinct in the observed edges.
- Both observation files match the previously qualified corrected references
  byte for byte. Every handler variant retains its declared outcome across
  all 28 prefix/rate/phase combinations.
- The recorded viewer displays all 84 cases and preserves every plotted sample.
  Browser checks cover scenario selection, zoom, playback and keyboard cursor
  control. Source, license, receipt and embedded-data corruption is rejected.
- The new package admission tests and all existing reviewer tests pass: 33
  unit tests. These use labeled synthetic fixtures; they are not additional
  circuit simulations.

The normal [reviewer command](../../../demo/reviewer/README.md) executes this fresh
recognition/native sequence followed by the five original demonstrations.
The final release receipt records combined completion, preservation comparisons,
archive checksums and the independent export audit. The package retains the
exact executed source and original logs.

## Exact routed-circuit replay

All 84 corrected native cases also passed against the netlist from the prior
CMOS5L physical-design run. The entire observations file is byte-identical to
the RTL reference, SHA-256
`bc770f7273ba92be77dd05ee77837b98ba1302389955b43996891fedff4acb88`.

The simulator compiled exactly five Verilog inputs: the routed netlist,
a public-port wrapper and three pinned IHP functional cell-model files.
Behavioral ASIC RTL was not compiled. The netlist SHA-256 is
`54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30`.
The independent auditor checks these identities, physical-input provenance,
actual program/phase/driver results and complete GPL/PDK notices. Eleven
deliberately changed case or artifact records were rejected.

The separately packaged prerequisite overlay contains 76 hash-checked files.
A fresh source archive plus that overlay passed the unchanged launcher's
preflight and reference re-audit offline. This is evidence that the dependencies
relocate; it is not a second simulation. The reproduction guide uses the image
ID from a reviewer's own pinned-runtime build instead of assuming that the
original laptop's image already exists.

## Scope, attribution and remaining limits

One prescribed resolved-wire prefix runs while the preconstructed MCP23017
peer is bus-isolated. At idle the unchanged peer connects with its state
preserved; the ASIC remains armed and receives no reloading or rearming command.
This does not establish arbitrary traffic recovery. The test covers six
distracting prefixes plus an idle control, two bus cadences and two phases;
the program's watchdog is 52.416 ms from initialization.

Native Linux handler excerpts use explicit transport, mutex and IRQ-service
shims, not a running kernel. Complete upstream source, executed excerpts,
notices and GPL-2.0 text accompany the native programs. The new reviewer adapter
and mapped launcher retain GPL-2.0-only headers. The production RTL and recipe
remain Apache-2.0. IHP model copyright headers and complete Apache terms remain
with the models. The source-bound [comparison](robust-trigger-review.md)
credits Tempo and Loom and preserves the capable-baseline result: matching
outcomes, a smaller tested instruction image here, and lower latency for Tempo.

The mapped replay uses zero-delay FUNCTIONAL/SIM models, without SDF or
extracted delays. No new physical flow, analog pad, board, metastability or
manufactured-silicon experiment is implied. This release strengthens the
demonstration and reproducibility; it does not establish overall superiority,
universal uniqueness or an award prediction.
