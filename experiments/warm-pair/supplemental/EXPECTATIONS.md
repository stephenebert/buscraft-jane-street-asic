# Additional controls suggested during the main trial

Separate from the original freeze. Written after the two primary RTL results, the synthetic transport checks and the five RTL controls were known, before running the additional live DUT cases. Report every result including failures. Same RTL and sensor programs except changing B by 1 temperature count in the bad-CRC case, and using the single 0 C program for the reference.
1. One sensor throughout. Both kernels read A alone as t=21000 and B alone as t=34000, each with CRC YES.
2. Both from the start. In each kernel one inventory sweep should register two devices. Individually addressed reads should return A t=21000 and B t=34000, both YES.
3. B first. Start with B alone, add A without rescanning. Expect Linux 5.6.0 to broadcast and report the exact same YES t=0 as when A came first. Linux 7.3.8 should read B t=34000, YES.
4. Near miss. With A discovered and then B joining at 34.0625 C, Linux 5.6.0 should see 00 00 23 05 7f ff 0c 10 0c, calculate 0d, retry and report CRC NO. Do not equate this with suppressing t=0. The same case on 7.3.8 should return 21 C, CRC YES.
5. Zero only. A at 0 C alone. Both kernels should return YES t=0, nine bytes identical to the successful overlap.
Use QEMU and RTL only for these extra checks, no new gate replays required for them.
Also count all 406 unordered pairs of distinct integers in [6,34] using identical fixed settings. We know from the pre-run arithmetic that 13 pass CRC, two give the exact zero, and not all successful results are new temperatures. This is a selected grid, not a random sample.
