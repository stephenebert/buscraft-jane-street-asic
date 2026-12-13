# How Linux detected an unanswered I²C address

Linux 7.3.8 ran in QEMU. Its stock GPIO I²C controller drove the simulated clock and data pins. A diagnostic addressed an unused address. On all four attempts the data line stayed high during the acknowledgement clock, and Linux returned `ENXIO`. The next read from a present device succeeded. This happened in all eight stock-driver boots.

The [earlier temperature experiment](reviewer-start.md#two-drivers-reported-a-temperature-the-sensor-never-sent) used a test adapter to return an error and showed how the stock DS1621 and LM77 drivers converted it to 0 °C. Here the Linux controller determined the error from the pins. The stock sensor drivers handled healthy reads in this experiment. The missing-address diagnostic was a separate userspace request.

| Recorded check | Result |
|---|---|
| Stock sensor drivers reading a present device | All 80 temperatures agreed with the bytes on the pins, including 40 genuine zero readings. |
| Diagnostic reading an unused address | All eight boots recorded four unanswered attempts, followed by a successful request to the present device. |
| Locally repaired sensor drivers after a disconnect | All eight recovery runs returned an error on the temperature read and fetched fresh bytes on reconnection. |

Each total includes RTL and functional routed-gate simulations. The gate model used the submitted netlist without propagation delays.

I later [opened both wires with the stock drivers loaded](../evidence/README.md#reconnecting-the-sensor). That recording shows what each driver returned after I reconnected the sensor.

## Check the recordings

Download `Buscraft-linux-pin-evidence.zip` from [this repository's releases](https://github.com/stephenebert/buscraft-jane-street-asic/releases). It is a supplement to the [seven-file tagged release](current-release.md#check-all-seven-downloads).

The archive's SHA-256 is `883ca2d2dea4db3346182eebce92554d2c8d7425d5980b75786aaf88683b2db7`. From your download directory, run the following with Python 3.8 or later. The check uses only the Python standard library.

~~~sh
unzip Buscraft-linux-pin-evidence.zip
cd Buscraft-linux-pin-evidence
python3 -B verify.py --controls
~~~

The verifier compares Linux's results with the recorded pins, checks the file hashes and rejects three altered records. To check the netlist against the original release as well, place `Build7-release.json` beside the ZIP and run `python3 -B verify.py --release-manifest ../Build7-release.json` from the extracted directory. Both checks work offline.
