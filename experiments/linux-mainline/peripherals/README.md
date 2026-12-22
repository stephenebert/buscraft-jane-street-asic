# GPIO reconnects and HX711 reads

Run `python3 verify.py` here with Python 3.11 and the standard library. It
decodes [the captures](captures.zip) in memory and compares the results with
[one row per boot](results.csv). To inspect an individual case, try

```sh
unzip -p captures.zip gpio/ds1621-disconnect/console.txt
unzip -p captures.zip hx711/run3-stale/alarm.csv
```

These are ARM64 QEMU guests talking to Build 7 RTL at 50 MHz. Linux was
`c912c0c963de8cfd561de2f7711a06eb3a623f6c` (7.4.0), except for the one
7.3.8 comparison. Each folder has run settings and input hashes in
`inputs.json`, selected guest lines in `console.txt` and the original trace
tables. The checker works from recordings. It cannot establish the provenance
of the guest images or measure electrical behavior or timing on silicon.

## DS1621 and LM77

Read 1 had the target connected. In the disconnect cases I opened both I²C
lines for read 2, reconnected for read 3 and waited nine seconds before
read 4. The stock drivers returned zero after 16 and 24 unanswered addresses
respectively. Both repeated zero without a single GPIO callback on the
immediate retry. Read 4 fetched 28 °C and 32 °C respectively. The patched
drivers are local controls. Both returned ENXIO on read 2 and fetched fresh
data on read 3. The positive and zero controls stayed connected throughout.

For the two DS1621 delay cases I added `sleep 1` after reconnecting. At
HZ=100, 7.3.8 still served zero after 1.134 s. Mainline fetched 28 °C after
1.105 s. This fits the change from 750 ticks to 750 ms. Two observations
cannot locate the precise expiry point.

`PIN_RANGE` gives the callback count before and after each read. For example,
`PIN_RANGE 3 1671 1671` means read 3 made no calls. The checker compares
`transport.tsv` with both sides of the switch in `pins.csv`, decodes I²C bytes
and ACKs, checks the switch log in `fixture.tsv` and hashes the program words
in `readback.csv`. In the summary, `operations` includes device discovery,
`callbacks` gives the four per-read counts and `mC` means millidegrees Celsius.
The retry gap uses the guest clock from read 2 returning to read 3 starting.
The pin timestamps use simulation time.

## HX711

Start with run 3. For A A B B A, nominal B returned 6,407,047 twice. With
A's word on B both B reads succeeded and returned 9,581,654. Seven frames
took 178 clocks. The monitor knew the two intended words and flagged stale
frames 4, 5 and 6. Linux discarded frames 3 and 6 on channel changes, so two
bad samples reached the caller.

The checker lines up `gpio.csv` requests with SCK and DOUT in `pins.csv`.
It uses each frame's clock count to select the next channel, reconstructs
the 24-bit words and checks the alarms in `alarm.csv`. Each alarm rose
between falling edges 24 and 25 and lasted 4.86 µs. The 568 operations
include channel markers. QEMU paused during busy polls (`pauses.csv`).
For completed runs the three signal logs match the included hashes from the
earlier gate recordings. The new runs used RTL.

The upstream HX711 driver was unchanged. The GPIO fixture's set callback
now returns zero and its platform device uses a disabled `avia,hx711`
device-tree node for match data. Two boots never reached acquisition.
Run 1 stale lacked IIO files and run 2 nominal timed out waiting for them.
Both had zero clocks. The cause is unresolved. Both run 3 boots found IIO
on the first check, so neither used the added probe retry.
