# Full Linux acquisition boundary

Declared before execution on 30 October 2026.

Use the unchanged qualified 40 MHz Buscraft RTL and production 84-word reply
sequence. Keep the real Linux driver probe, metadata, two direct sysfs reads and
three raw IIO scans. Add 0, 1 or 7 direct diagnostic reads before starting the
unchanged specialized buffered application. One explicit ARM request follows
its existing buffer-enable barrier. A separate local virtio-serial channel
acknowledges engine-zero STOP/START through the public loader, with CS idle.
It must not reload either program, reset the chip or stop engine-one UART.

The three acquisition reads must show the same healthy, open-circuit fault and
recovered -10.25 degree literal rows, with no host writes or reloads between
reads. Independently reconstruct every public SPI word, account for every
kernel/socket transfer and inspect public loader transactions at the arm boundary.
Decode UART throughout diagnostics, the arm interval and acquisition, including
its fixed bit timing. Retain all raw observations and failures.

Three positive boots differ only in extra diagnostic count (0, 1, 7). Two negative
boots use the zero-extra case and identical guest, kernel and application bytes:
(1) acknowledge ARM but omit its public STOP/START, (2) change only the firmware
advance immediate from one to zero. Both must be rejected for wrong wire words
and literal application rows. Observer controls must reject missing ARM evidence,
a deleted diagnostic transfer and an inserted acquisition host transition.

Source snapshots and dependency hashes are fixed before execution. The pinned
local Docker image, kernel and fixture module are cached; the guest and
application are freshly compiled. No network, hardware, hosted workflow or paid
service is used. One persistent RTL DUT serves each complete guest run. RTL time
pauses during QEMU/IPC waits. This is a synthetic Linux SPI fixture and explicit
controller handshake, not continuous physical Linux, SDF or board qualification.

Pass requires all three positives and both expected negative rejections, exact
source identities, actual driver binding, full diagnostics, acquisition cleanup,
public-pin evidence and observer controls. A timeout or missing case is failure.

UART continuity will require the literal B/C stream, continuously enabled output and exact 64,050 ns B-to-C / 64,075 ns C-to-B frame-start spacing at 40 MHz. The latter counts ten 256-cycle bit intervals plus LOAD/COUNT, with one additional JMP on the C-to-B loop. This checks phase continuity through the public arm, beyond merely decoding valid bytes.
