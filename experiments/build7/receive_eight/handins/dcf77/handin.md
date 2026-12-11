# DCF77 receiver hand-in

`firmware.py` assembles a 254-word image for one engine. It reads pad 0, checks pulse widths and spacing, and uses the two missing-second gaps to align the frame. It checks the fixed control bits, minute BCD, and all three even-parity groups. A valid closing pulse triggers one binary minute report at 1 Mbaud on pad 3. The engine drives only pad 3 and keeps it high between reports. After a framing or parity error, the receiver waits for a continuous low interval longer than an in-frame gap before looking for the next priming pulse.

The receiver targets the accelerated trial timing with finite acceptance windows. It does not validate the hour and date values beyond their parity groups, and its sampled edge checks do not guarantee rejection of brief glitches between samples.

The public Python practice trace produced 46, 35, and 57 in their specified windows with no report for the inverted P1 case. The engine remained running without a fault, and the trace showed no overlap between the peer and firmware drivers. Additional Python-model checks exercised all 60 minute values and recovery after parity, control, pulse-width, marker, and minute-BCD errors. Verification used the Python model only.
