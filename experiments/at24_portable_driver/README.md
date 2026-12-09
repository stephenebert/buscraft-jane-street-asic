# Whole portable EEPROM driver through the ASIC pins

October 2, 2026. This gate is declared before its first execution. It asks whether
an ordinary complete portable driver can use the existing programmable ASIC
fixture through its documented transport callbacks, without extracting helper
bodies or modifying the library, production RTL, device model, or 58-word image.
It is an integration demonstration, not a new bug, originality claim, comparison
advantage, or full device/OS/hardware qualification.

## Frozen inputs and gate

Compile the entire MIT-licensed LibDriver `driver_at24cxx.c` and its header from
revision `aa2a2a39375b7e936bc7081526df00bbd66da28e`; exact source and license hashes
are in `sources.json`. Bind the documented callbacks in `bridge.c`. Only one-byte
8-bit-address transfers at address 0x50/offset 3 are supported. Use the normal
public init/configure/write/read/deinit API with value 0xCA and initial buffer
0x35. Unsupported requests fail explicitly. Sixteen-bit callbacks are present
because initialization requires them, but refuse invocation.

The unchanged library requests a six-millisecond delay after its write. The
parent must advance exactly 120,000 actual 20 MHz RTL cycles for that request.
Neither virtual time nor ACK/data may come from wall-clock sleep or an invented
transport return. Each case retains the existing 262,144-cycle whole-session
watchdog and a 256-request native bridge bound.

| Selected personality | Expected observed outcome |
| --- | --- |
| Instant-ready | Public write/read succeed; the returned byte is 0xCA. |
| Busy for 2 ms after observed write STOP | Six-ms delay permits read success and 0xCA. |
| Permanently busy after write STOP | Wire address NACK; library reports read error and preserves initial 0x35. |

All cases must finish with no core/protocol error, completed STOP and released
target pins. The library's error convention is 1 for failed read, whereas the
transport reports -5 for sampled address NACK. Preserve both, without expecting
the Zephyr helper's retry count or return convention.

After simulation, independently decode saved transitions and bind actual
controller samples, incoming public RX/model events, response authorization,
native requests/replies, six-ms advance and final library result. Deliberately
alter copies of the saved report to check rejection of a wrong final byte,
fabricated error success, shortened delay and corrupted model input. These are
auditor controls, not chip faults or additional library executions. A trace,
compile or unsupported-shape error is an unsuccessful gate, never relabeled as
a behavioral result. Keep every failed attempt.

## Reproduction

From the repository root:

```sh
python3 experiments/at24_portable_driver/run.py --output build/at24-portable-driver-NEW
```

The launcher downloads only the three exact hash-pinned public upstream files
before execution, or accepts `--source-cache` containing those files. The
supplied cache must match all hashes. Execution uses the existing locally cached
Linux ARM64 reviewer image over the local Docker Unix socket with networking
disabled and read-only source. It never pulls an image. Output must be fresh.

The default image is the previously validated reviewer runtime. This is not a
full Zephyr kernel, target-CPU execution, physical device or performance study.
The driver does not retry: its fixed delay is allowed and expected. Passing
proves this documented callback route works for the bounded workload; it does
not establish arbitrary device or transaction support. Earlier negative and
comparison results are unchanged.

## Candidate-edit extension declared before first execution

The same launcher also accepts `--candidate /absolute/path/driver_at24cxx.c`.
Compile that complete external source file with the pinned upstream header and
the identical adapter, model, program and verdict logic. Store its own hash and
full source separately from the immutable upstream reference; do not attribute
candidate modifications to upstream. No function extraction or restriction to
three helper bodies applies. The fixed callback/one-byte workload contract still
applies; unsupported traffic is an error. Requested delays from zero through ten
milliseconds are supported, always honored exactly, with the total watchdog
unchanged. Existing upstream requires six milliseconds.

Before evaluating utility, create an explicitly synthetic candidate copy with
the normal eight-bit write branch's sole `delay_ms(6)` changed to `delay_ms(0)`.
Locate that exact source occurrence unambiguously; the sixteen-bit branch must
remain unchanged. This is an intentional regression, not an upstream defect
discovery. It must pass instant-ready but fail the 2-ms busy read while the
permanently-busy error remains correctly reported. The unchanged upstream and
an independently supplied repaired six-ms file must pass all three contracts.
Do not change the adapter or fixture between these files. If the mutation cannot
be located unambiguously, stop instead of guessing. Preserve unfavorable results.

Exit 0 means all three behavioral contracts pass; exit 1 means at least one
completed contract shows a behavioral regression; exit 2 means unsupported
input, build/runtime failure or invalid/incomplete evidence. Delays and the
number of read retries may differ for a candidate, so do not require the exact
upstream six-ms trace for candidate success. The independently decoded bus must
still justify all callback and final results, and no candidate may invent
success after NACK.

Also predeclare a seven-ms candidate in the same eight-bit branch: it must pass
all three contracts under the existing watchdog. This checks that acceptance
depends on behavior rather than matching the upstream source or six-ms delay.
The 2-ms busy fixture remains a declared bounded profile, not qualification of
all timing specifications of every AT24-family device.

Before first execution, the host selection mode is set to paired: instant and
busy interpretations follow the same input and hold at their first disagreement.
The case's selected interpretation is scripted. Six-/seven-ms correct programs
need not disagree before a normal read; zero-delay mutation should expose the
held ACK/NACK disagreement. The stuck-busy case selects busy on that disagreement.
This uses the existing unmodified selection and freshness logic, not a new
interactive benefit or human usability result.

## Exact-source amendment before candidate execution

The first mutation precondition refused the expected literal `delay_ms(6)`:
that form came from a cached main-branch web view, while the verified pinned
revision computes `page_delay_ms` using a device-type switch. No candidate was
created. The pinned AT24C01 case contains exactly one `page_delay_ms = 6;`
assignment, and the selected eight-bit write branch calls that value. The
candidate gate therefore changes only that AT24C01 assignment to zero/seven,
and restores zero to six for the repaired file; all other device profiles and
both callback call sites stay unchanged. The same behavioral gates apply.

The first upstream run completed all three simulated public API sequences but
was rejected by the new independent auditor: it confused phase-entry records
named `sample_ack` with actual sample records. Phase-entry records lack a
`bit` field. The correction uses the original auditor's existing `"bit" in
event` discriminator; actual sample-to-pin equality is unchanged. Run 01 and
the refused candidate preparation remain preserved, and a fresh run 02 must
pass after this checker repair. No chip, model, firmware or driver source is
changed by the repair.
