# Recoverable-trigger reviewer release

This release integrates the existing 61-word recoverable trigger into the
reviewer package without changing the production ASIC, qualified program,
traffic matrix, native handlers, peer, or corrected controller phase rule.
It preserves the original five demonstrations and their historical receipts.

## Acceptance gates declared before the fresh package run

1. In a new committed private checkout, run the ordinary reviewer command.
   The pinned Linux ARM64 runtime must compile and execute fresh evidence with
   network disabled, read-only source and a read-only container root.
2. Reproduce all 112 qualification cases and 84 native-driver cases. Require
   byte-identical observation files against the preserved qualification03 and
   corrected native02 references, as well as independent public-pin decoding.
   Actual native edge phases must retain the two distinct source phases.
3. Retain the original five demos and compare their existing recorded traces.
   A failure is preserved and corrected in a new run, never overwritten.
4. Replay all 84 corrected native cases through the exact routed netlist from
   the passing physical-design run. Compile only that netlist, its three PDK
   model files and a public-port wrapper; require complete observation equality
   against the corrected RTL run. Verify the loaded instruction words.
5. Check evidence/source binding and rejection of changed records. Inspect the
   aggregate report and recorded viewer in a browser, including prefix, rate,
   phase and handler selection, zoom and playback.
6. Freeze source, results, licenses, prerequisites and hashes into a private
   local release. Preserve the main checkout's HEAD/index and unrelated work.

The recognition fixture supplies prescribed resolved-wire prefixes while the
MCP23017 peer is isolated. The peer joins at idle with unchanged state; the
ASIC remains armed. The watchdog bounds the run to 52.416 ms. The native C
handlers use explicit transport, mutex and IRQ-service shims. This is not a
running Linux kernel, physical sensor, measured board or analog simulation.

The routed replay is a zero-delay functional check, not a new physical-design
run or timing proof. Its physical assets and corrected RTL reference are
separate prerequisites; the normal reviewer command reproduces RTL evidence.
The prior comparison found matching outcomes with Tempo and lower latency for
Tempo. This release makes our reproducible application easier to inspect; it
does not establish overall superiority or predict a competition award.
