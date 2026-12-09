# SocketCAN test contract

This is a new host test of the existing four CAN images at revision
`c1f69f7729c74150a8be757c8ad8abf700e753ef`. Freeze the four image hashes before
drawing a local random seed. SHA-256 of the seed followed by a one-byte
index supplies the first byte of each request. This private local ordering
is not an independently witnessed registration. Use 11-bit IDs, DLC 1,
125 kbit/s and the existing 80 ns digital RXD delay.

1. Boot Linux under QEMU, attach its slcan line discipline to a serial
   channel and bring up can0. Read actual outgoing serial frames and feed
   valid replies back through the line discipline. Exclude local loopback.
2. Seed the node with ID 223. Deliberately damage the CRC of a second
   Linux write (258). Expect no ACK and no reply to that write. The next
   reply must still use the first good byte.
3. Hold ten successive Linux frames at the bridge until the start of a
   pending node send. The IDs in hex are 155, 755, 554, 655, 455, 755,
   155, 655, 554 and 755. Node ID is 555. The smaller ID must win each
   race. The loser must retry without a second application send, request
   edge or loader command. Peer retry is an adapter function.
4. Use one explicit final request edge to drain the last reply. Corrupt
   the last CRC bit at the simulated adapter receiver on that first
   attempt. Withhold ACK and require an unchanged automatic retry. Never
   forward the rejected copy to Linux. Validate each reply independently
   against the preceding good byte XOR A5. Verify order, counts, pin
   ownership, CRC, stuffing, acknowledgements, quiet checks and readback.
5. Compare every recorded external pin change on RTL and hosted functional
   gates. Repeat at least both directions of arbitration with slow-corner
   propagation delays. Replay the signed-off images and the same inputs.
   Reject altered recordings. Report all differences and negative results.

The fixture supplies request edges on UIO7. The chip does not initiate a
reply from Linux traffic alone. Linux exchanges frames. The adapter controls
bit timing, ACK, retransmission and fault injection. Record no claims about
physical hardware, latency of the paused guest or general CAN compliance.
