# Which thermometer did I unplug?

The five rules below are an excerpt from my local file. I saved it at 2026-12-28T05:09:57Z, before opening the binary recording. I had already read the two IDs in the description. The full file also covers an unrelated experiment. Its SHA-256 was `27952ab4d0966d6f53899f1d9e8b7b5e9a86b850922a09dc21db29250679a4ef`. The timestamp is mine.

1. Use sigrokproject/sigrok-dumps onewire/ds18b20/2xds18b20.sr. Expected
   ROMs (printed most significant byte first, independently from README)
   8d011627f794ee28 and 330216255487ee28. Record provenance and hash. Validate
   Dallas CRC8, search command, branch choices and slot counts independently.
   Use the two complete enumeration passes of the initial search (through the last
   direction slot needed), preserving recorded transitions at the native time scale.
   May crop before reset, omit long idle between passes, align start, and stop before
   later unrelated functions. Log edits. No re-encoding from decoded values in primary trial.
2. Give only the captured bus levels to fixed Buscraft firmware in RTL. It may know
   protocol and number of passes. No ROMs in firmware, initial SRAM, host commands
   or questions to Buscraft. Recover both IDs in the chip's own SRAM. Disable the
   recording. Firmware-only reload allowed, no reset, host data transfer or internal
   state injection. Emulate two independent listeners, each on its own open-drain
   output joined externally in simulation to one pulled-up wire. No drive high.
   Scope is discovery, not conversion, scratchpad or compliance.
3. Primary Linux test: use fresh stock kernel 1-Wire searches with a bit/reset
   adapter that has no access to IDs, no triplet or search oracle. Exactly the
   expected ROM set, no extras, all four subsets (both, each alone, neither).
   Switch off the first found device and verify the other survives. Check
   presence results and each bit, complement, direction and each device's silence
   after losing, where present. Check that a changed reply or ownership is caught.
   A saved or generated schedule alone cannot count as live Linux.
4. Demonstrate generalization to requests absent from the training recording:
   run an independent legal search choosing the opposite branch first on a
   discrepancy, and change standard-speed slot timings. Verify both identities,
   all triplets and individual source pads. If a training branch matches by
   coincidence show an unobserved command path by also testing a single device
   where both originally answered. Deliberately perturb at least one recorded
   observation offline to demonstrate verifier sensitivity. Include a different
   CRC-valid pair as a secondary RTL anti-hardcoding control, kept separate.
5. Routed-gate requirement: use preserved Build 7 routed netlist with actual
   propagation delays and annotation checks. Replay the captured training bus and
   Linux master requests, never responses, for both and the first-found removed,
   at least one timing corner. Compare the same pin-level judgments with RTL.
   Label any partial prefix, time scaling, unsupported checks, memory models,
   or no live kernel in the replay. More corners are optional. No inferred pass.
Record compile/input versions, firmware sizes, decoded evidence, limitations and
replay instructions. Distinguish direct end-to-end, model tests and replays.
