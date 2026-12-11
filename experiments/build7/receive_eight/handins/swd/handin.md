# SWD target hand-in

`firmware.py` assembles to 245 words for one engine. It samples SWDIO against the peer's SWCLK and decodes the complete request header. It implements DP SELECT, DPIDR and RDBUFF, plus MEM-AP TAR reads and writes at AP 0/bank 0. An AP read returns the previous posted value and posts the current TAR for RDBUFF. The initial TAR and posted values are zero.

TAR and SELECT writes commit only after the target verifies data parity. For the bad request-parity frame, SWDIO stays released throughout the ACK slots. The receiver waits for a run of high reset clocks followed by an idle zero, then resumes scanning. TAR survives line reset. The target actively drives ACK and read bits, including parity, and releases SWDIO at both turnaround samples and during host fields.

The target assumes the established session and idle spacing specified by the profile. A malformed or unsupported request header requires line reset to resynchronize. SELECT controls APSEL and APBANKSEL, with FAULT returned for the supported AP headers while another AP or bank is selected. Other register addresses, DP banking, session activation and memory access through TAR are outside this implementation.

The public Python model passed 372 sample-aperture checks and returned RDBUFF values `200001D0`, `20000054`, `20000054` and `20000270`. A second model sequence passed 1,117 sample-aperture checks, including different TAR values, an invalid write-data parity bit, and AP selection faults. Both runs checked for host/target drive overlap and ended with the engine running and SWDIO released. Verification used the supplied Python model.
