# One responder, one image

Write firmware.py using only `from tools import protocol_program as p`. Provide
`assemble()` with no arguments returning a sequence of 1–512 unsigned 16-bit
words made by `p.Assembler("flex-quad-wide-v1", instruction_set=p.WORD_INSTRUCTION_SET)`.
No external data, input parameters, prediction from the examples, helper engines
or reloading. Inspect the input bits and compute replies on chip. Implement only
the assigned role. Remain running with drivers released at the end. At 50 MHz
UIO0 is the host clock, UIO1 is bidirectional data with a passive pull-up. Direct
mapping. Drive only data, never contend. Start after at least 5 us idle. Each
session begins with fresh reset. Read the public example in example.json and run
`python3 -B try.py` in your room as often as useful. Submit firmware.py once.

For all roles, sample rising. Data must be stable from 100 ns before to 100 ns
after each rising edge, throughout high for I2C. Except on I2C, change data on
falling edges and drive both values on replies. Clock starts low and pauses low
for 6 us between frames after the trailing clocks. The host supplies every clock.
Only these finite exchanges are graded. No system initialization or other messages.

## mdio

500 kHz, 50% duty. Clause 22 MSB first, 32 ones preamble, start 01, opcode
01 write or 10 read, five-bit PHY and register. PHY 1 has two 16-bit registers
16 and 17 initially zero. Read-only 18 returns their XOR. Write turnaround 10
then data from host. Read turnaround Z0 then 16 bits from target. Ignore PHY 2
writes and stay released on its reads. One released trailing clock. Expect
interleaved writes, reads, and other-PHY traffic.

## i2c

400 kHz, low 1400 ns, high 1100 ns, idle high. Start or repeated START has
1200 ns hold. The controller waits 400 ns after falling before driving a zero.
Open drain only. ACK each byte of a write to 7-bit address 0x32 carrying two
bytes x,y. Repeated START, ACK the matching read address, return CRC-8 of x,y
only (polynomial 0x07, MSB first, initial and final XOR zero). Host NACK then
STOP. Ignore 0x33 write address followed by STOP. No stretching or arbitration.

## sdcard_sd

Native SD CMD8 on CMD, 250 kHz, 50% duty. MSB first. Host sends byte 0x48,
32-bit argument 0x000001xx (unknown check byte), CRC7 over these 40 bits
(polynomial x^7+x^3+1, initial zero), end bit one. Check CRC. Four released
clocks, then for valid requests return R7 (0x08, same argument, fresh CRC7,
end bit one). Remain released for all 48 reply clocks on invalid CRC. Eight
released trailing clocks in both cases. Remain receptive to the next request.

## swd

500 kHz, 50% duty, SWD transfers in an already connected debug session. Wire
order: 1, APnDP, RnW, A2, A3, even parity of those four control bits, 0, 1.
One released turnaround clock, then target drives the three ACK bits. Initial
AP read at address 0 gets WAIT (010 in wire order), one released turnaround,
no data. Thereafter each group writes a fresh 32-bit scratch value to AP 0,
reads AP 0 (posted, deterministic dummy value zero in this fixture), then reads
DP RDBUFF (address 12) to collect that value. OK ACK is 100 in wire order.
On writes release for one turnaround then receive 32 bits LSB first and even
parity. On reads drive 32 bits LSB first plus even parity directly after ACK
then one released turnaround clock. All host parity valid. Every transfer ends
with eight host zero clocks. No error handling beyond the first WAIT.
