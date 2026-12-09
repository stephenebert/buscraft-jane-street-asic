# Build 6 single-bus fault isolation

6 December 2026, before simulation. Use the previously compiled models of hosted run 47606329584, four unchanged images and the original 11.3 ms timing fixture. Compare four fresh loads in each view. Each load gets a valid round, a challenge round and a recovery round with new values. No loader traffic, restart or reset is allowed between rounds. All four engines must remain active. The views are RTL, gates without annotation, and routed fast, typical and slow gates with maximum-tuple propagation delays. Require the same 3,072 known unsupported standard-cell timing checks per annotated run and no other diagnostic. The five SRAM check sections already omitted in the adapter are unchanged.

| Challenge | CAN | LIN | SMBus |
|---|---|---|---|
| clean | ACK | 3C A7 89 | 01 3F |
| can | one CRC bit flipped, no ACK | 3C A7 89 | 01 3F |
| lin | ACK | PID D2, silence | 01 3F |
| smbus | ACK | 3C A7 89 | command 91, NACK |

All requests are taken from the original three-bus pin fixture. In the challenge round, repeat the first valid request on each healthy bus and substitute its malformed counterpart on just the designated bus. On recovery use ID 73F and data FF, PID 61 and command 7E. Values are hexadecimal. The three rounds shift CAN, LIN and SMBus by (0, 0, 0), (3125, 9375, 18750) and (−30018750, −19993750, 137521875) ps respectively from their original start times. The four recordings in each view use identical offsets, so a scheduling change cannot mask a fault.

Require three overlapping transactions per round, correct pin ownership, all decoded requests and replies, rejection only on the bad bus and recovery without a reload. Within each view compare both healthy buses against the matched clean recording, including every output-enable transition and the CAN loopbacks when CAN is healthy. Report any timing shifts separately even if decoded behavior agrees. Reject deliberate recording errors. The experiment tests the three named errors in simulation. It uses no shared data SRAM, analog bus model or physical device.
