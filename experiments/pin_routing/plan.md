# Configurable protocol-pin routing experiment

Plan recorded before implementation and testing, 2026-10-09. Baseline release:
`b352ee58c043d0c8842faf3f10698f24f0f1e8c2`. This experiment preserves that
release, its production RTL, final package and physical evidence. It is not a
qualified replacement. The repository remains private.

## Specific improvement

Keep two independent 128-word, four-logical-pin engines and their existing ISA.
Let each logical pin select any of the eight physical UIO pins. This permits
arbitrary placement and shared input observation: one engine can generate a
bus transaction while the other monitors the same wires, without external
loopback jumpers. Each logical pin also has a hardware output-ownership bit.
At most one logical pin across both engines may own any physical output.
Read-only aliases are allowed. Ownership is a reservation, not inferred from
the current output enable. Reset defaults reproduce the fixed-bank design.

This does not add pins, instruction storage, FIFOs, DMA, more logical pins per
engine or direct inter-engine events. Routing is an established technique;
the experiment makes no new verification-method or superiority claim.

## Interface frozen for this prototype

Each engine has an active and a shadow 16-bit descriptor, four nibbles in
logical-pin order. Nibble bits 2:0 select physical UIO 0..7 and bit 3 permits
driving that pin. Defaults: engine 0 = 0xba98, engine 1 = 0xfedc.

Use the existing staged-byte operation (operation 1) to provide a route nibble.
Control bytes 0x10..0x13 consume that staged byte into shadow pins 0..3. Reject
missing staging, upper argument bits, or a running engine, including PAUSE.
Consume staging on either acceptance or rejection. Control 0x14 atomically
commits all four shadow entries only while stopped, with no existing loader
error and no duplicated output ownership within or across engines. Rejection
sets the selected loader error and preserves both active descriptors. STOP and
CLEAR restore the selected shadow to its active descriptor, without changing
active routes. Global reset restores both default active/shadow descriptors.

Transport 3 selectors 2..5 read active logical route nibbles 0..3. Existing
selectors 0 (RX) and 1 (status), host framing, instruction encodings, startup,
clock rate and normal instruction cycle counts retain their meanings. New
host helpers prevalidate whole configurations before I/O, never reset or stop
the peer and read back each committed descriptor. Firmware directions are
masked by ownership; an input-only mapping cannot drive, even with DIR set.

## Acceptance and rejection gates

1. Run the existing architecture and host compatibility tests against the
   candidate with default routes. Preserve and explain any changed result.
2. Exercise all 64 logical-to-physical input mappings and all 64 output
   mappings through public host and UIO pins, both engines and data levels.
3. Show unchanged protocol firmware working on non-default physical pins.
   Demonstrate one engine generating a UART byte and the other receiving it
   through shared input mapping, with independently decoded public pin output.
4. Reject cross-engine and within-engine output conflicts atomically. Check
   running/paused updates, malformed arguments, missing staging, partial
   configuration, STOP/CLEAR, reset and ownership masking. The peer must remain
   running and keep its original output trace during accepted/rejected updates.
5. Deliberately disable ownership validation or masking in separate copied
   candidates. The relevant public-pin acceptance checks must detect the faults.
6. Synthesize complete baseline and candidate with the same local tools and
   CMOS5L library. Retain source hashes, logs, inferred writable memory and
   cell-area comparison. Reject this prototype's preliminary resource screen
   if mapped area increases more than 10 percent. This is a declared budget,
   not proof that routing or 20 MHz timing will pass.

Full new placement/routing, extracted timing, official precheck, routed replay,
board/Linux/tool migration and release reproduction are required before
promoting a successful candidate. The old chip's physical qualification must
never be presented as qualification of this changed RTL. If any gate fails,
preserve the failed result and retain the existing release.
