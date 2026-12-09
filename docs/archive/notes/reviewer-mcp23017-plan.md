# Interrupt-effect application in the reviewer package

Completed validation: see the [review](reviewer-mcp23017-review.md) and
[source-bound receipt](../../../results/reviewer_mcp23017_package.json). The original
requirements below are preserved.

October 2, 2026. Extend the existing reviewer package with the completed
MCP23017 application. Preserve the seventeen-case experiment, its controls,
production RTL and the EEPROM/SPI/UART demonstrations. This is packaging and
reproduction work, not a new physical or productivity claim.

Before accepting the package:

1. Pin the five Linux source files and complete GPL license in the existing
   Linux ARM64 runtime. Download only at image build, verify exact digests,
   and pass the explicit offline cache and base-Python `vvp` launcher to the
   experiment. Compile fresh native helpers during the run.
2. Commit only the relevant project work locally, leaving unrelated working
   files untouched. Run the normal wrapper from that committed revision:
   clean local clone, read-only source and container root, hidden host build
   products, and no execution network. No push, SSH or remote computation.
3. Require all seventeen MCP23017 cases, all original acceptance checks and
   all sixteen rejected receipt mutations. Bind native sources, source
   snapshots, trace artifacts, auditor identity and report identity to the
   checkout and runtime. Keep ordinary callback matches and stale-refusal
   limits. Compare the new traces and outcomes with the earlier native run;
   report actual differences rather than assuming byte identity.
4. Keep the existing EEPROM, SPI and UART acceptance gates. A combined report
   is complete only when every demonstration and audit passes.
5. Generate a recorded viewer with identical-data/different-effect choices,
   the old/fixed diagnostic paths, all case evidence and source/license links.
   Its animated bench view illustrates intended component roles using measured
   digital trace states; it is not an electrical board simulation, wiring
   guide, video of hardware or qualified MCP23017 FPGA fixture.
6. Inspect the page and its controls in a browser, verify local links, and
   reject incomplete or altered reports. Check fresh-output refusal and
   bounded cancellation cleanup for the extended subprocess pipeline.

Retain failed attempts and their logs. Add a new package receipt and review;
do not replace historical evidence. Existing EEPROM board preparation does
not automatically qualify the new IRQ/policy connections or MCU software.
No parts are purchased or programmed by this work.
