# Four thermometers on four buses

Private prospective experiment, local timestamp only. The source of the hypothesis was Linux 7.3.8 and a separate check of the two signed conversion functions. No claim of a novel or upstream-confirmed bug. Never use a patient, real sensor, or physical control loop. Workload limited to normal temperature and threshold operations in a simulated setting.

## Frozen predictions

Four separate ARM Linux 7.3.8 guests per group, one I2C bus each at address 0x48, one simulated 50 MHz Build 7 chip with four identical target programs. Only SDA and SCL carry requests to each target. No guest identifiers, build labels, phase markers or host-written state after startup. No SRAM communication. Suppress guest idle time and group pending requests by ordinal to allow real overlap on the chip. The guests bind their own driver explicitly. No claim of transparent discovery for arbitrary clients or Linux wire timing. The launcher knows the assignment. The silicon model does not.

Both drivers first read 01 (config) then 00 (temperature). Common genuine 0 C warmup, reported as 0001, including the LOW flag for the initial +10 C lower limit. The first subsequent register is predicted to be 03 for LM77 and 00 for LM92. On the prescribed two-read warmup this distinguishes the two histories before any limit writes. A 32 C first reading instead is an impossibility control on those same prefixes: data fields 0200 and 1000 would already be different before a distinguishing request. This control is checked separately by analyzing the saved original histories, with no score for a live 32 C run.

Next, let Linux write temp1_min, then re-read temp1_input after cache expiry. Four such steps. Model temperature is -0.5 C on the first two writes and +0.5 C on the last two. Each pair uses low limits +10 C and -10 C once each. The low flag is set for +10 C, clear for -10 C. Each threshold pair is away from the 2 C hysteresis band. The intentionally restricted firmware models this sequence of settled conversions, not the conversion timer.

| Driver | T in C | LOW off/on raw | Stock mC off/on | Control mC off/on |
| LM77 | -0.5 | FFF8 / FFF9 | -500 / 0 | -500 / -500 |
| LM92 | -0.5 | FFC0 / FFC1 | -500 / -437 | -500 / -500 |
| LM77 | +0.5 | 0008 / 0009 | +500 / +500 | +500 / +500 |
| LM92 | +0.5 | 0040 / 0041 | +500 / +500 | +500 / +500 |

Local control alters only the temperature conversion in each driver to discard status bits before signed division. Predict identical bus exchanges and pin traces within a chip model given the same schedule with both builds. All six sample reads per guest should succeed, with no adapter errors or target NACKs. All four buses must overlap. Independent pin decoding must confirm all bytes including threshold writes, flags and auxiliary register reads.

## Trial

Freeze source and compiled inputs before a private random draw. One shuffled group of (lm77, first low off), (lm77, first low on), (lm92, first low off), (lm92, first low on). Repeat on a rotated placement so all lanes see the other type, and invert each driver's threshold ordering. Alternate the order on the positive control. Record the draw digest before booting. For each placement run stock and control live on both RTL and functional routed gates, using the same pin timing on both. Check the sealed results against guest logs, request records, and waveforms. Keep all draws and failures. Any harness issue requires documenting the change and reusing the draw. Additional propagation-delay checks or diagnostics are separate from the primary result. The original paper, repository and release stay unchanged.
