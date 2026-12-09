# Pico preparation integration gate

September 27, 2026. This plan precedes the new C-host/RTL integration run.
The existing model, 58-word image, ASIC, ULX3S build and prior results stay
unchanged. This is preparation for a bounded physical smoke fixture; it does
not port the historical Zephyr helpers onto a Pico yet.

The portable C model must match the existing Python semantics. Its separate
differential study uses the original 256-cycle launch guard. The physical
preparation profile uses a declared 4,000-cycle (200 us) guard, preserving the
single 262,144-cycle watchdog and 40,000-cycle programming interval. This larger
guard includes the host's 100 us command timeout, the controller low phase,
explicit modeled execution costs and a provisional capture-latency allowance.
The 0.8 us packing interval does not bound total capture age: joined RX FIFO
and DMA service add latency before samples reach RAM. The guard remains subject
to later clock calibration and measured FIFO/DMA and CPU service time;
compilation is not worst-case execution-time evidence.

Use one core invocation: write 0xCA to offset 3 at address 0x50, wait a declared
100 us between controller transactions, then random-read one byte. The smoke
controller optionally retries once after 5 ms following its first failed
pointer write. Model inputs must come from public RX and sampled START/STOP,
not from the controller's request object. No USB interaction occurs inside
the armed host/controller path. The recorder samples independently through
input-only PIO/DMA and exports a finite trace after capture.

Before hardware, run these exact integration cases through public RTL pins:

| Case | Required observation |
| --- | --- |
| Paired instant, 200 us decision | First disagreement selected once; two transfers; read 0xCA |
| Paired busy, 200 us decision | First read address NACK; one delayed retry; three transfers; read 0xCA |
| Fixed instant and fixed busy | Same respective wire results; no comparison/selection |
| Busy without retry | Two transfers; one sampled NACK; no fabricated read byte |
| 2,500 us stale decision | Reject the obsolete choice without launching its reply; reset releases target drive |
| Capture loss | Stop and reset, rather than act on unreliable timing |
| Missing host ACK observation | Bounded timeout and reset |
| Slower HAL | Four core clocks per captured-word read and twenty per GPIO write still complete inside 10 ms |
| Stopped host | A 14 ms suspension at disagreement lets the unchanged ASIC watchdog release the bus before software cleanup |
| Bus already low | Refuse to trigger the controller on a non-idle bus |
| Premature DONE | A controller that stops after only the programming write is not accepted as completing the write/read fixture |

The final two controls and a deadline check immediately after the decision
delay were added after the first exploratory run. That run passed its first
nine cases but the suspension case returned a stale-model error before checking
the expired host deadline. Outputs and logs are retained; the corrected full
matrix must pass in a new directory.

Assert controller DONE immediately at the final STOP transition to expose
frontend synchronization races. Require both the frontend's paused state and
the independently sampled STOP before accepting completion. An independent
wire decoder checks actual bytes and ACKs, and C boundary timestamps must
match sampled wire transitions. Preserve failed attempts and their corrections.
The RTL peer and packed-capture model do not execute SDK I2C code, PIO or DMA
silicon; all three MCU images also need separate cross-compilation and review.

Cross-compile host policy/control variants, no-retry/retry controller variants,
and the passive recorder with the already pinned SDK/toolchain. Package
dependency notices with firmware. Record source hashes, tool identity, ELF/UF2
hashes and resource use. Reject capture exports with bad CRC, incomplete data,
loss/overflow or incompatible clock metadata. No board purchase, USB probing,
programming, SSH or public release belongs to this preparation gate.
