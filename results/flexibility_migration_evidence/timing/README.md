# Timing migration evidence

`manifest.json` binds the final source hashes, local tool versions, commands,
271 passing unit tests and raw replay records. Every `.gz` file decompresses to
the original bytes; both compressed and original SHA-256 hashes are recorded.
The source paths identify where this local run produced each receipt.

The final candidate checks passed on both engines: 18 instruction-level cases,
5,942 public-pin observations and 256 SPI/UART timing replays from 288 analyzed
cases. An intentionally wrong JPIN decoder produced 264 mismatches and was
rejected. Separate legacy UART and SPI pin replays passed. Earlier fixture
failures are retained and described in the manifest; they are not passing
candidate evidence.

Run `python tools/check_flex_timing_migration.py --output-dir <new-directory>`
from the repository with the documented Python/cocotb/Icarus dependencies.
The report is `../../flexibility_migration_timing.json`. This measures ideal
digital timing, not manufactured hardware or the new host transport's latency.
