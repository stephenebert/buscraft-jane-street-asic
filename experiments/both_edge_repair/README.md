# Explicit event metadata for the pinned GPIO interface

This experimental kernel/driver extension preserves observed edge direction
through the standard Linux GPIO event interfaces. It changes no Buscraft RTL,
peripheral model, pulse width, existing qualified source or prior expectation.
The baseline is the earlier `capture_fix` recompiled against the same new
kernel, with the optional callback absent. The candidate is `edge_snapshot`.

`gpio_chip.get_irq_event_level` is an optional **event snapshot** callback,
separate from `.get`. The candidate exposes its immutable physical level only
during synchronous `handle_nested_irq`, for that pin and the current task.
Multiple actions can inspect it. A separate spinlock protects the scoped state;
neither that spinlock nor the bus mutex is held during nested dispatch. On
return the metadata is invalidated. Ordinary GPIO reads remain unchanged.

Both V1 and V2 cdev classification use the optional callback, invert active-low
polarity once, and reject invalid or negative metadata without a GPIO fallback.
A chip without the callback retains the normal live-read path. No userspace ABI
is added. The driver dispatches each selected transition in the observed
cached-to-owned-capture-to-current sequence. At most two entries per pin are
stored on the handler's stack; there is no persistent queue of unseen edges.

Prepare in a new output and new kernel volume:

```sh
bash experiments/both_edge_repair/prepare.sh \
  --runtime-image sha256:YOUR_QUALIFIED_RUNTIME \
  --original-volume YOUR_QUALIFIED_KERNEL_VOLUME \
  --new-volume buscraft-both-edge-YOUR_NEW_NAME \
  --artifacts /absolute/path/to/linux-integration-01 \
  --dependency-release /absolute/path/to/completed-dependency-release \
  --output build/NEW_PREPARATION
bash experiments/both_edge_repair/run.sh \
  --runtime-image sha256:YOUR_QUALIFIED_RUNTIME \
  --prepared /absolute/path/to/build/NEW_PREPARATION \
  --output build/NEW_RUN
```

The old volume and inputs are read-only. Networking is disabled. The pinned
kernel workspace is copied to the new volume; the changed GPIO core, kernel,
both driver variants and fixture are rebuilt. Hash-bound source derivations
are checked before the 24-boot execution freeze and again during audit.
The run includes V1 rising/falling/both-edge controls, V2 both-edge 1500/1800 µs,
and V1 active-low both-edge 1500 µs. Each case performs an ordinary live value
read and compares concurrent UART against an isolated reference.

The new 1500 µs both-edge requirement is two observed directions. The old
experiment's coalesced requirement and its retained results remain unchanged.
The previous 1800 µs requirement for rising then falling is retained.

The exact candidate C fragments have 2,063 snapshot and lifecycle controls,
including all pins, active-low inversion, absent/error callbacks, wrong owner
or pin, multiple actions, post-dispatch invalidation, repeated service,
unflagged pins and partial read failures. These use mocks, not Linux or a bus.
The Linux cases retain the GPA0-only ideal peripheral model.

This extension cannot recover transitions absent from the samples. A fall
between GPIO snapshot and terminal read-clear can disappear. Independent live
reads can clear interrupts. Repeated pulse histories can produce the same
samples; no unique count then exists. Across pins, dispatch order is not a
hardware ordering, and timestamps are dispatch times. Hardware capture and
cdev buffering are bounded. Failed I2C reads publish no partial metadata but
may already have cleared hardware capture. Software debounce is unsupported
for this pinned MCP nested-IRQ setup and is outside the test contract.

Derived kernel/driver code and embedded patch material are GPL-2.0-only; retain
upstream notices and the corresponding source and GPL license. The portable
packet excludes executable boot binaries and explicitly limits its re-audit
to sources, receipts and observations.
