# Controller and verification follow-up

This review fixed two controller recovery paths and made the acquisition check's
scope explicit. A selected sensor fault or a stopped peer's loader error can now
be cleared before reloading, without resetting the other engine. Cross-bank pin
assignments have an explicit reservation-release step. The serial service also
has a `detach` operation, so a caller can leave it without resetting the board.

The service samples CS before and after acquisition restart and status checking.
These samples refuse an observed active selection; they cannot lock the SPI bus.
The caller must keep that bus idle throughout the handshake. The post-read check
samples fault status once. It does not validate rows, and its receipt says so.

## Results

| Check | Result and scope |
| --- | --- |
| Controller regression | 111 tests pass, including the 28 focused service/adapter tests. The focused 28 also pass with optimized Python. |
| Service through production RTL | Two test functions pass at both 20 and 40 MHz. Ten recovery/routing scenarios run at each clock. Restart restores the healthy/fault/recovery sequence; omitting restart repeats the final frame. |
| Concurrent UART | Restart and no-restart runs agree on UART output and enable for 390,409 common core cycles at 20 MHz and 755,689 at 40 MHz. Recovery scenarios separately check that the peer remains running and no global action occurs. |
| Core boundary follow-up | 512 RX copy/reversal cases and 20 controls pass; eight deliberately broken variants fail through the expected state mismatch. One disabled-watchdog transition property passes and its broken variant produces a checked counterexample. |
| Core follow-up runner | 26 controls pass normally and with optimized Python. The real simulator/prover run also passes from a source-only export with optimized Python. |
| Public-port runner | 13 baseline tests pass and all nine named defects are detected. Its 23 error-handling controls pass normally and with optimized Python. Crashes, missing results and compiler failures cannot count as detecting a defect. |
| Saved acquisition packet | All 344 manifest entries and the five recorded cases are checked again. This restores observations; it is not another Linux execution. |

These categories overlap and are not a combined test total. The earlier core
replay and formal archive remain unchanged. Its ten proof jobs cover nine
distinct model/property checks: the ownership model is proved twice. The earlier
countdown checks cover PAUSE, WAIT, WAITPIN and byte operations with a budget
above one. The new disabled-watchdog property is a separate narrow check.

## Reproduce

The [boundary follow-up](../../../experiments/current_core_followup/README.md) documents
its source-only command and required Python, Icarus and Yosys tools. For the
controller checks, use the Python test environment described in the
[command troubleshooting guide](review-command-troubleshooting.md):

```sh
python3 -m pytest -q \
  test/test_continuous_service.py test/test_adapter_review.py

BUSCRAFT_ADAPTER_OUTPUT=build/service-review-new \
  python3 -m pytest -q test/test_sensor_service_rtl.py
```

The RTL test also needs `iverilog` and `vvp` on `PATH`. Choose a new output name;
the test refuses to overwrite an earlier run. The output includes the paired
`service-review-new-recovery` directory. The
[controller guide](../../../demo/asic-bringup/SENSOR-SERVICE.md) gives the wiring,
clock declarations, recovery steps and acquisition contract. The
[public-port reproduction notes](review-command-troubleshooting.md) give a
separate output name for the mutation runner.

The [receipt](../../../results/newcomer_review_20261105.json),
[file inventory](../../../results/newcomer_review_20261105_manifest.json) and
evidence archive (`results/newcomer_review_20261105_evidence.tar.gz`, not included) bind the
changed sources to the reports, logs, XML, source snapshots and traces. Earlier
attempts remain present. `packaging-exclusions.json` lists each omitted generated
simulator executable; the restored acquisition packet is retained in full.

## Limits

The hardware files are unchanged. Service execution uses CPython and an
SDK-shaped facade connected to zero-delay production RTL. This is not execution
under the board's MicroPython or SDK and does not qualify controller latency.
The core checks start from constructed binary states; they do not prove every
program or reset-reachable history. No SDF simulation or board/silicon measurement
is added. Dependencies were reused locally.

The saved documentation-check summary describes the document hashes checked at
that point. Those checks do not certify subsequent editorial changes. The
archive separately captures the exact twelve changed executable-source files
and the unchanged production RTL used by these checks.
