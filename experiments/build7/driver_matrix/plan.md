# Before the first guest trial

Use the frozen Build 7 loader to program two engines once per boot. For each
supported Linux 6.12 hwmon driver ask for temperature through sysfs. Exercise
a baseline, a changed control, stale baseline, plausible wrong data, one
zero high byte, a missing read-address ACK and a first data bit delayed one
clock. Follow each fault with a normal request, without restarting either
engine or rebinding the driver. For SHT4x also exercise invalid temperature CRC.

The target must generate bytes and ACKs in firmware. The checker must see
the read address, ACK and high byte on shared pins. An out-of-band measurement
strobe distinguishes those reads from configuration traffic. No error flag
or received data comes from the controller. Record the complete pin history
and guest results on two models. Qualify a row only if the host traffic,
firmware response, alarm count and both model traces are accounted for.
Linux rejection, silent acceptance, stale cache and conversion of bus errors
to numbers are outcomes to report, not selection criteria. This tests specific
driver paths, not full sensor implementations or real-time operation.
