# Completed whole-driver candidate gate

October 2, 2026. The [predeclared integration and candidate gate](README.md)
passes. The complete pinned LibDriver AT24CXX C library, including an externally
supplied full-file candidate, now runs through its documented callbacks and the
unchanged ASIC public-pin fixture. No helper bodies are extracted.

| Supplied complete C source | Instant ready | Busy for 2 ms | Permanently busy | Exit |
| --- | --- | --- | --- | ---: |
| Upstream, six-ms delay | Pass | Pass | Pass: read error | 0 |
| Synthetic zero-delay edit | Pass | **Reject: premature read** | Pass: read error | 1 |
| Supplied repaired six-ms copy | Pass | Pass | Pass: read error | 0 |
| Supplied seven-ms edit | Pass | Pass | Pass: read error | 0 |

For the zero-delay candidate, the instant interpretation would ACK address
`0xA0`, while the 2-ms-busy interpretation would NACK. The existing paired
frontend holds that first disagreement at recorded cycle 8,721 before the
selected response launches at cycle 8,729. Selecting busy returns a sampled
transport error `-5`; the actual library returns read error `1` and preserves
its original buffer `0x35`. Selecting instant lets the same candidate read
`0xCA`. This makes the omitted write-completion wait visible in a real library
edit. Selection is scripted, not a human-speed physical debugging measurement.

The six-ms and seven-ms sources wait long enough and need no normal-case
disagreement. The seven-ms result checks that acceptance is behavioral, not
source-identity matching. Every supplied file retains the permanently-busy
negative control. The zero-delay change is an intentional synthetic mutation
in the AT24C01 `page_delay_ms` assignment, not a discovered upstream bug.

Across four runs, all twelve case executions have valid independent evidence:
eleven satisfy their contract, and the intended early-read case is correctly
rejected. There are 773 counted audit assertions, plus the reused independent
public-RX/response-authorization/model-timing checks. Four distinct saved-evidence
corruptions are rejected for every supplied file. Both active pin observations
and an independent saved-transition decoder support callback return bytes,
address NACKs, STOP completion and the requested delay. Repaired-source traces
are byte-identical to upstream in all three cases.

The local matrix receipt (`build/at24-portable-driver-matrix-01/report.json`,
kept in the engineering workspace)
records all four immutable result hashes, 204 verified file bindings and the
common sixteen input hashes. Its SHA-256 is
`b50ab323124840c4df8c37d6f75f3ee24ff3e7696650743b09f67442d44441a3`.
All full upstream sources, header, license, candidate files, complete compiled
binary, compiler/transport logs, source snapshots, offline container receipts
and raw pin traces remain in the respective fresh build directories.

The first upstream attempt remains an error receipt: the new auditor confused
phase-entry records with observed sample records. Requiring the actual `bit`
field corrected that event selection; equality against independently observed
pins was not relaxed. The first candidate-preparation attempt also remains:
its expected literal-delay syntax was absent in the actual pinned source, so
it refused to create a mutation. Exact-source inspection located the AT24C01
assignment, and its amendment preceded every candidate execution. The successful
upstream rerun and all candidates use identical final fixture/adapter inputs.

This provides a bounded developer workflow: pass an edited complete driver to
`run.py --candidate ...` and receive a wire-supported regression verdict. It
does not prove arbitrary driver support, a full Zephyr application, hardware
interoperability, faster diagnosis, unique capability or an advantage over a
competent timing-aware native emulator. The two-ms profile is not general AT24
datasheet qualification. Production RTL, existing firmware/model, original
experiments, prior comparison ties and unrelated working files are unchanged.
