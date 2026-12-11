# Microwire hand-in

The 69-word image implements x8 WRITE and READ at address 0x12. It samples
DI on synchronized SK rising edges and commits a complete eight-bit write
when CS falls. A four-bit write followed by deselection is discarded, so the
next read returns the last committed byte. During a read, pad 3 drives the
dummy zero and eight data bits through deselection, then releases. Pads 0–2
remain inputs throughout, and the engine continues listening between frames.

The supplied Python practice model returned 47, 4, 4, and 106 on the
public trace. All 36 reply windows were actively driven and stable from
400 to 620 ns after their SK rising edges. DO released 70 ns after each
read deselection. Local model tests also passed write/read and four-bit
write rejection for every possible byte value.

The byte starts at zero on engine start and is held in a volatile engine
register. This image covers the trial's single address and assumes writes
are already enabled. Other addresses, write-enable and erase commands,
busy polling, and sequential reads are outside its scope. Timing was
verified with the Python model.
