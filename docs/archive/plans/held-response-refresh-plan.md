# Refresh a held EEPROM response

October 3, 2026. This bounded improvement addresses a usability limit in the
existing interactive debugger: when peripheral time changes the proposed reply,
the only existing recovery is to abort the session. Add an explicit refresh
before response authorization, recomputing the proposal while preserving the
same pending input, controller process and held bus transaction. The existing
model preparation operation supplies the mechanism; this is not a new algorithm.

## Scope and interpretation

Change the interactive host adapter and command interface only. Do not change
production RTL, firmware, device models, launch guards, watchdogs or prior
experiment results. Preserve the old abort behavior when a stale response is
continued without refresh. A known superseded ID must be rejected without
destroying the new pending proposal. Refresh must be explicit, must require the
current proposal identity, and must not authorize or emit a response itself.
Keep immutable before and after observations and the original disagreement.
No rollback after authorization, model unretirement or device-time rewind is
supported.

Waiting can change the bug being investigated. In the finite-busy case, waiting
until programming ends permits ACK and may conceal the original immediate-read
failure. The interface and review must explain this; a refreshed success is not
evidence that the driver was repaired. Human reading time does not advance this
digital simulator. No human-speed physical interaction is demonstrated.

The comparator is our previous abort-only interaction on the same engine, not
Tempo, Loom or a competent general emulator. Both current arm labels receive
refresh. An ordinary callback can implement the same operation. An improved
product action does not establish overall superiority or additional originality.

## Acceptance fixed before execution

Run five fresh sessions using the existing complete public-pin RTL fixture and
native historical fixed-driver helpers. These remain extracted helpers with
documented shims, separate from the complete-driver gates.

| Case | Action at first ACK disagreement | Expected result |
| --- | --- | --- |
| Legacy stale choice | Advance 40,000 clocks and continue the original busy proposal | Existing safe abort, no native completion |
| Expired refresh | Advance 40,000 clocks, refresh, attempt the old ID, then continue the fresh ID | Old ID refused while still paused; both fresh replies ACK; same native read completes with CA; neither model retired at refresh |
| Still busy refresh | Advance 1,000 clocks, refresh, choose busy | Fresh proposal still disagrees; selected NACK is observed and the fixed driver subsequently recovers |
| Permanent busy refresh | Use permanent busy, advance 40,000 clocks, refresh, choose busy | Still disagrees; bounded native read error, never fabricated success |
| Near expiry refresh | Advance until 128 clocks before the busy deadline, refresh, choose busy | Existing 256-clock launch guard rejects before emission; no native completion |

Use semantic mode for four cases and generic mode with the same disagreement
predicate for still-busy refresh, showing the feature is not exclusive to an
arm label. The old-choice rejection must occur against the exact saved ID.

Validate actual saved wire transitions and controller requests across each
refresh: no SCL rise, START, STOP, new driver request, retry or consumed input;
same pending response kind/event/revision; new proposal identity; unchanged
history, selected/retired models and bus ownership. For resumed cases, decode
actual controller ACK/data samples and compare them with emitted pins and native
returns. Preserve original and new candidate/time snapshots. A wrong identity,
rewritten initial proposal, fabricated model retirement or inserted bus activity
must cause the evidence checker to reject a corrupted copy. Source hashes bind
the run, and old artifacts and unrelated work must remain unchanged.

Stop if safe refresh needs resetting/replaying a transaction, changing silicon,
rewinding time, undoing authorization, weakening a timeout, or bypassing the
existing launch check. A failing test remains recorded; correct defects with a
fresh run directory rather than replacing its result. No selection probability
or universal uniqueness claim follows from success.
