# Pre-execution bounded autonomous Linux value check

2026-10-30. Reuse pinned cached ARM64 Linux Image, unchanged maxim_thermocouple
driver, existing kernel SPI fixture module, and specialized buffered application
sources. Rebuild the same application source and a derived guest in cached local
7d05ca9e runtime without network. No kernel/module/RTL changes. Snapshot candidate
99caff/6767da/5b23fa and source-bind all inputs.

Expected outcome: one preloaded 84-word healthy/fault/recovery hold-last program
at40MHz supplies exactlythree real Linux-triggered SPI transfers to one buffered
application process, producing the existing literal healthy/fault/recovery rows.
A guest-only adapter removes the existing two direct and three preliminary raw
reads so the three programmed responses go directly to the buffered application;
metadata, realdriver binding, barrier and cleanup checks remain. Record the exact
source derivation. Preserve the original bridge and guest files unchanged.

Run a normal reload-before-each-read comparator with the samethree wire words and
same guest/application. Independently reconstruct bits from public SO, compare
socket responses to kernel transfers and display rows, decode continuous peer
UART, validate 25ns actual clock edges, and require no host UI changes anywhere
between autonomous startup and final acquisition. Comparator must retain three
reload records and observable host activity; autonomous run must have none.
This is RTL/time-frozen IPC integration, not physical Linux, continuouswalltime,
SDF, sensorconversion, or hardwareFIFO evidence. Retain failures; stop if kernel
or majorbridge changes are required.
