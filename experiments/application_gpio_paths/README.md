# GPIO application-path follow-up

This adds real Linux coverage for previously unbooted subscription paths:
V2 single-edge requests, V2 active-low requests, and V1 active-low single-edge
requests. It also checks V2 line offsets and both sequence-number fields in
actual application records. Compiled handlers alone cannot establish these
ABI and logical-polarity behaviors.

The twelve declared cases run against the earlier capture-only driver and the
observed-edge candidate in the same previously built patched kernel. Each
pair uses the same GPIO input and concurrent UART program. There are 24 boots.
`plan.py` declares all required ordered event labels and final live values
before execution. Expectations are application requirements for both variants;
known baseline failures remain failures. V2 requests contain exactly one line,
so request and per-line sequence numbers must both begin at one and increase
for every delivered record. No-event controls must produce no records.

Run with a qualified preparation from `experiments/both_edge_repair`:

```sh
bash experiments/application_gpio_paths/run.sh \
  --runtime-image sha256:YOUR_QUALIFIED_RUNTIME \
  --prepared /absolute/path/to/qualified-both-edge-preparation \
  --output build/NEW_GPIO_APPLICATION_RUN
```

The preparation, cached runtime and kernel are reused read-only. Guests are
rebuilt, and the runner freezes complete source, guest/module/kernel hashes,
firmware and expectations before starting Linux. It checks the actual kernel
and initramfs bytes, public bus/input signals, application event records, live
value reads and full concurrent/isolated UART observations. `audit.py` retains
the earlier observer and source/binary checks and adds exact declaration and
V2 record-metadata checks. No production RTL or prior experiment is changed.

These are GPA0-only digital Linux/RTL tests. They do not cover multi-line
ordering, reconfiguration, close/reopen lifecycle, FIFO overflow, debounce,
real GPIO interrupts, analog behavior or physical timing. Linux/IPC waiting
does not advance the model clock. This tests an experimental historical kernel
extension, not current upstream Linux or manufactured hardware.

The source guest derivation retains the upstream Linux GPL-2.0-only code and
notices. Additional notices are in `experiments/APPLICATION-NOTICE.txt`.
