# 1-Wire scratchpad endpoint

`firmware.py` assembles to 348 words for one engine. It decodes Skip ROM (`CC`), Write Scratchpad (`4E`), and Read Scratchpad (`BE`) from DQ. A write commits TH and its Dallas CRC-8 only after receiving `00` for TL and `7F` for configuration. A reset during the write abandons staged data, retains the last committed TH and CRC, and starts a new command sequence with a presence pulse.

Pad 0 is the only driven pin. Its latch stays low, and the firmware enables the driver only for presence and read-zero pulses. The engine returns to passive reset detection after the last read slot.

The implementation is scoped to the supplied standard-speed digital waveform and fixed scratchpad fields. TH initializes to `4B` before the first successful write. The endpoint supports only the assigned commands and TL/configuration values.

The public Python capture matched all four expected scratchpads, including the unchanged third read. All eight presence pulses started 30.07 µs after reset release and held low for 120.02 µs. All 166 read-zero pulses covered the 14 µs sample and stayed within the allowed windows. The capture showed no overlapping drivers or other device drive, and the engine finished running and fault-free. A separate model trace passed power-on readback, TH values `00` and `FF`, a reset partway through a payload, and rejection of an invalid configuration. Verification used the supplied Python execution model.
