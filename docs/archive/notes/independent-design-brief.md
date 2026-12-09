# Independent design brief

Read this file before the project README or research archive if you want an
independent first pass. The original review used `docs/originality-handoff.md`
to compare candidate ideas with prior work. That handoff is outside this checkout.

## Objective

Find and substantiate an original, useful contribution for the Jane Street
protocol-emulator ASIC competition that could make the entry distinctive.
The desired result is a specific architectural mechanism, useful capability,
or verification method with evidence. A polished standard implementation or
a faster model alone does not settle originality. Do not promise selection.

Official brief:
https://blog.janestreet.com/protocol-emulator-asic-competition/

Check the current brief. On September 21, 2026 it calls for an open-source,
general-purpose, reprogrammable protocol emulator, starting with UART/SPI/I2C.
It targets IHP 130nm CMOS5L through Tiny Tapeout with a current 6x4-tile limit.
An 8x4 expansion is only being considered. The deadline is January 18, 2027.
Distinctive functionality and novel design or verification methods matter.
A new theory, a commercial field bug, and an advantage in every metric are
not stated competition requirements.

## Approach

1. Read the official brief and propose at most three concrete candidates
   before reading our existing ideas. Explain each mechanism and a useful
   demonstration, not only a name or collection of features.
2. Read `docs/originality-handoff.md` and the relevant linked audits. Preserve
   existing work, but independently reassess its conclusions.
3. Search primary sources and current relevant implementations for the
   strongest counterexample to each originality claim. Distinguish known
   components, the precise residual contribution and unresolved uncertainty.
4. Select at most one candidate for the smallest decisive experiment. State
   the ordinary competent comparator and rejection criteria before building.
5. Report what the evidence supports. An engineering contribution can have
   tradeoffs. Do not treat renamed standard techniques, missing search hits,
   passing tests or speculative winner predictions as originality evidence.

Use judgment and proceed with bounded research. Keep the scope to protocol
emulation, chip architecture and verification of our own design. Read the
handoff before editing or making repository changes.
