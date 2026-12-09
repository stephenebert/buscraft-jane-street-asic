# Refresh a held transaction without restarting

October 3, 2026. The interactive EEPROM debugger now supports explicit refresh
of an uncommitted response. All five cases in the
[predeclared plan](../plans/held-response-refresh-plan.md) pass through actual RTL pins.
This is a small improvement to our current interface, not the proposed larger
change in project direction or a superiority result against another tool.

## What a developer can do

While a live session is paused, inspect its current proposal, explicitly advance
device time if desired, then ask for a new proposal for the same pending input:

```sh
python3 tools/live_eeprom_session.py command --output build/MY_SESSION --action inspect
python3 tools/live_eeprom_session.py command --output build/MY_SESSION --action refresh
python3 tools/live_eeprom_session.py command --output build/MY_SESSION --action continue
```

The CLI binds refresh and continuation to the currently displayed proposal ID;
`--proposal-id` permits an explicit saved identity. Refresh consumes no device
clocks and emits no reply. The record retains the original and new observations.
An explicitly superseded ID is refused while leaving the fresh proposal paused.
Ordinary stale continuation without refresh still aborts as before. Refresh is
unavailable after authorization; launch-time expiry still aborts safely.

Waiting is a timing change, not a driver fix. If the EEPROM finishes programming
while its reply is held, the refreshed ACK can let the pending read succeed.
The original NACK proposal remains evidence of the earlier assumption. Wall time
spent reading this interface does not advance simulated device time.

## Observed results

| Case | Result |
| --- | --- |
| Original choice after 40,000 clocks | Safely aborted, preserving previous behavior |
| Refresh after 40,000 clocks | Both models proposed ACK; old ID refused; original native read returned CA in one attempt with no scheduler sleep |
| Refresh after 1,000 clocks | Still disagreed; selected NACK reached controller, then fixed driver recovered |
| Permanently busy device | Still disagreed; native driver returned bounded error |
| Refresh 128 clocks before expiry | Existing 256-clock launch guard refused emission |

An independent transition decoder checked held SCL, released SDA, absence of
additional bus input and controller retry during the hold, controller samples
against pins, and completed native outcomes. Refresh preserved the input
history, pending response revision, driver requests and active models. Four
altered evidence copies were rejected: reused identity, rewritten original
proposal, invented retirement, and inserted clock activity. Six additional
mocked-I/O checks used the actual choice method and real session model.

The first integration attempt is retained at `build/eeprom-refresh-01/`. Its
new auditor incorrectly required the response-window annotation in the final
pin sample preceding the host's opening of that window. The annotation becomes
observable on the next simulated cycle; the pins were held correctly. The
corrected audit checks the physical pins throughout, the annotation on subsequent
samples, and absence of response authorization. Fresh run 02 passes. No device
implementation or expected scenario outcome changed to resolve this error.

## Reproduce and interpret

```sh
python3 tools/check_eeprom_refresh.py --output build/eeprom-refresh-NEW
```

This uses the cached Linux ARM64 reviewer image over the local Docker Unix
socket, with no network during execution. It refuses an existing output path.
The [receipt](../../../results/held_response_refresh.json) binds source and results.

This fixture executes authentic extracted historical C helpers with shims,
not the separate complete Zephyr or LibDriver integrations. No human productivity,
physical hardware, analog timing or competing-product advantage is measured.
Generic and semantic modes receive the same new operation. Production RTL,
firmware, models, watchdogs, physical design and historical results are unchanged.
