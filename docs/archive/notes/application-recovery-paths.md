# A failed write must not hide a stale retry

The retained recovery demonstration stopped approvals before the final ACK and retried the same bytes. It showed that Linux received an error and could continue, but it could not distinguish a fresh retry from an accidentally replayed payload.

The new test stops approvals before each ACK in turn. One Linux application keeps its I2C descriptor open, receives the failed result, requests a target rearm, and changes its payload from `00 5a` to `01 a5`. The observer follows those bytes from the application through `I2C_RDWR`, the kernel adapter and the actual RTL pins. UART runs on the other engine throughout.

| Initial operation | Linux initial result | Observed initial wire bytes | Linux retry result | Observed retry bytes |
|---|---|---|---|---|
| Every approval arrives | Success | `40 00 5a` | Success | `40 01 a5` |
| Approval lost before address ACK | `EIO` | `40` | Success | `40 01 a5` |
| Approval lost before first data ACK | `EIO` | `40 00` | Success | `40 01 a5` |
| Approval lost before final data ACK | `EIO` | `40 00 5a` | Success | `40 01 a5` |
| Deliberately stale retry application | Success | `40 00 5a` | Success | `40 00 5a`, rejected by the observer |

`40` is the address byte for a write to I2C address `0x20`. Each failed operation releases SCL **16.000050 ms** after its first hold. The observer checks NACK and STOP, verifies that a stale RESUME cannot drive the pins again, and confirms that only the selected engine is explicitly rearmed. Each 50 ms run contains at least **779 complete UART frames**, with the complete output and enable trace equal to its isolated reference.

The last row is a separate, deliberately faulty guest binary, executed through the real kernel and RTL. Both calls return success. The observer still rejects it because the requested new payload never reached the pins. Every other recovery, kernel and UART check passes for that control. This is why a return-code-only test would have missed the mistake.

Each of the five boots also attempts three invalid kernel replies: an excessive positive transfer count, a wrong response id and a truncated response. The real fixture rejects them before accepting the valid reply. In addition, all **44 corrupted copies** of the four positive observations are rejected. Those observer controls are not extra Linux boots.

## What the new case caught

The first attempt exposed a gap in the new test harness. When the approval process exited before reading any request, the socket could report `ECONNRESET` instead of clean EOF. The reader aborted before the chip's watchdog could act. The new harness treats both as a closed approval channel and still rejects a crashed approval process. The failed attempt is preserved, and the full five-case run was repeated successfully without changing any expected outcome.

## Reproduce and inspect

- [Entry command and frozen expectations](../../../experiments/application_recovery_paths/README.md).
- [Results and source identities](../../../results/application_recovery_paths_20261028.json).
- Source, logs and pin observations (`results/application_recovery_paths_20261028_evidence.tar.gz`, not included), including the failed first attempt.
- [Restoration check](../../../results/application_recovery_paths_20261028_restoration.json): all 196 retained files matched their hashes, and the independent observation audit repeated. Kernel, executables and boot archives are omitted from this portable packet.

The local verifier also checks the actual kernel, guest and fixture bytes and parses each initramfs to ensure the expected guest and module were booted. The portable replay checks retained observations and recorded identities; it does not claim to check omitted binary bytes or rerun Linux. Replay it with:

```sh
python3 -m experiments.application_recovery_paths.check_evidence
```

Review also caught a verifier gap: the initial checker trusted the case list in its own freeze record. The final checker binds the exact four-positive/one-negative plan, baseline RTL hashes, compilation and boot inputs. Regression tests reject an omitted case, a changed program source, a wrong boot input and altered RTL identity. The first packet's hash is retained with the verification addendum.

The run used the previously qualified local Linux runtime and kernel. It rebuilt the unchanged fixture module and both guest binaries. It did not rebuild the runtime or Linux kernel. The three production RTL files match the frozen engineering baseline byte for byte; the 11-word UART and 50-word ACK-target programs are unchanged.

This covers generic I2C write recovery. The target acknowledges bytes but implements no persistent register or storage state. Reads, multi-message transfers, physical-controller error mapping and real-device recovery remain outside this test. Simulation waits for Linux and local IPC without advancing chip time. There are no SDF delays or physical board/silicon measurements.
