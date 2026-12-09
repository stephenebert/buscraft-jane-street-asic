# Mapped input-synchronizer review

This bounded supplement inspects the request synchronizer and all four protocol
input synchronizers in the exact October hosted CMOS5L netlist and placement.
The separate [reset review](../../docs/archive/notes/reset-qualification-review.md) already
examines the reset-release chain. No RTL, placement or timing constraint changes.

The runner checks distinct flip-flops, one consumer along each first-stage path,
top-level alias consumers, actual cell coordinates and clock leaves. It traces
each intervening reset/enable gate's other input and verifies its Boolean
function against only `ena`, `rst_n` and `reset_release[1]`, as appropriate.
It reports the inserted hold-delay cells rather than assuming direct wiring.

OpenSTA checks five complete minimum and maximum interstage paths at each of
three Liberty corners using the unchanged 50 ns SDC and hosted nominal SPEF.
It retains expanded clock paths, setup coverage and unannotated-driver reports.
The ten unannotated drivers are accepted only when the actual netlist shows the
unused `uio_in[3]` and nine unconnected clock-load cell outputs. No timing
exception is added, and no cell is moved to obtain a passing result.

## Result and reproduction

`build/presilicon-cdc-review-06/report.json` records the passing executed review:
30 explicit paths, minimum setup slack 47.789970 ns and minimum hold slack
0.147184 ns. All three coverage reports are empty. The five stages' separation
is 14.88–44.80 µm; protocol inputs 2 and 3 use different clock leaves. Their
timing checks include those actual launch and capture paths. This is observed
placement, not proof that the `async_reg` annotation constrained the placer.

```sh
python3 experiments/presilicon_cdc_review/run.py \
  --output build/presilicon-cdc-review-FRESH \
  --native-sta build/tools/opensta-build/sta
python3 experiments/presilicon_cdc_review/test_run.py
```

The executed native OpenSTA is version 3.1.0, source revision
`2f6ccdaeee33bca0073918bafe352000ce243f5a`; the runner pins its existing binary
hash and records its identity. This differs from the earlier reset supplement's
Linux-container runtime. Omitting `--native-sta` selects the existing pinned
image through the local `desktop-linux` Unix socket, with no network or image
pull. Neither mode downloads dependencies. Fresh output is mandatory.

Retained attempts 01–05 are checker-preparation failures: quoted Liberty pin
directions, an unavailable local Docker daemon, an incorrect expectation for
expanded-clock report wording, unconnected clock-load output pins and six
expected output aliases. They do not represent failing silicon timing.
Attempt 06 contains the corrected checks and immutable source snapshot.

## Limits

These are three cell-library PVT corners with **nominal RC only**. The available
pinned flow supplies no RC-min/RC-max rules, so those corners are not claimed.
The generic block SDC models input timing relative to the core clock. It cannot
prove arbitrary asynchronous input phase, analog metastability probability,
MTBF, pad timing or the final shuttle's electrical behavior. Bundled loader
data still depends on the documented stable-data request/ACK contract.

The saved physical-flow power/IR reports use the flow's activity assumptions,
not an application waveform, and are not workload power qualification. This
review adds no power claim. Keep the final integration and fabrication gates
separate from these useful pre-silicon structural and timing results.
