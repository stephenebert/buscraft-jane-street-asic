# Captured single-edge notification repair

This is a separate candidate based on the exact historical `complete_fix`
source at Linux commit `884af72c90016cfccd5717439c86b48702cbf184`.
`patch.py` refuses any other source SHA-256. No original driver, experiment,
observer or requirement is edited. The unified patch, full corresponding
sources, build commands and compiled module identities are retained in output.
Derived kernel code and the handler harness are GPL-2.0-only; preserve the
upstream notices and `experiments/robust_trigger/LICENSE.GPL-2.0` with outputs.

The candidate adds a captured-direction alternative only for a flagged pin,
input-change mode, and single-edge subscription. It retains existing current
GPIO selection, so the opposite return edge is not lost. One combined OR
dispatches at most once per pin per service. Zero INTF still returns without
destructive reads. Both-edge behavior and level comparisons are unchanged.

This cannot reconstruct a FIFO of edges. A completed pulse on an unflagged
pin remains unreported, even if it appears in another pin's bank capture.
Repeated toggles between samples, bank-read races and destructive independent
GPIO reads remain limitations. The compiled snapshot controls intentionally
retain those boundaries; they are separate from the real-kernel wire runs.

Run with the same qualified dependencies as the prior pulse workflow:

```sh
bash experiments/short_pulse_repair/reproduce.sh \
  --runtime-image sha256:YOUR_PINNED_RUNTIME \
  --kernel-volume YOUR_KERNEL_BUILD_VOLUME \
  --artifacts /absolute/path/to/linux-integration-01 \
  --dependency-release /absolute/path/to/completed-dependency-release \
  --output build/NEW_DIRECTORY
```

Output must not already exist. Source, historical artifacts and kernel volume
are mounted read-only; the runtime is immutable and container network disabled.
The runner builds the candidate and three guest subscriptions, freezes source,
binary, plan and program identities, then boots each of nine inputs with each
driver. Baseline and candidate receive identical program/guest inputs. Each
boot also runs the unchanged concurrent UART and a separate isolated reference.
All eighteen raw results remain, including unmet baseline requirements.

The independent wire observer is the frozen pulse auditor plus the already
reviewed startup correction and an explicit subscription check for falling or
both edges. Two exact predeclared printk suffixes use the existing v2 console
adapter. No notification count is supplied by the driver or stimulus compiler.

For both-edge subscriptions, the Linux cdev handler reads current GPIO to
label events. The short pulse therefore requires only the established one
coalesced falling event; this is not recovery of its lost rising record.
The separate rising-only 1500 us requirement remains exactly one event.
