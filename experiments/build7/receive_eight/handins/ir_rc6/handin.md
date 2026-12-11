# RC-6 mode 0 hand-in

`firmware.py` assembles to 189 words. The receiver synchronizes to the leader falling edge on pad 0 and samples both halves of every symbol, including the double-width toggle. It checks the start, mode, toggle and address against the assigned profile and shifts the eight received command bits into RX. A failed check returns to leader acquisition. After 52T and an idle-high check, the firmware sends the command once at 1 Mbaud on pad 3 and resumes listening. Only pad 3 is driven, and its latch is set high before enabling its driver.

The public Python practice capture produced `0x99`, `0xB0`, and `0xF9` in their required windows. It stayed silent on the truncated leader and accepted the following valid frame. A generated test in the supplied execution model passed all 256 command bytes, with four leader-only frames, an invalid command symbol, and a wrong address interleaved.

The decoder assumes the assigned 1,111-cycle half-symbol and keeps a fixed sampling phase from the leader. It checks discrete sample points, so it can miss glitches or timing violations between samples. It supports the assigned mode, toggle and address only. Verification used the supplied Python model.
