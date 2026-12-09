# Portable C host against RTL

This test runs the same `demo/host/protocol_host.c` used by the Pico host against
the actual Verilog top-level loader and protocol pins. It does not replace the
host command sequence with a Python implementation. A small native shared
library wrapper calls reset, program load, SWD preparation and the breakpoint
demo in order.

Run from the repository root:

```sh
python3 demo/rtl/run.py
```

The runner needs a native C compiler, Python with cocotb 2, make and Icarus.
It uses this repository's existing `.venv` and bundled Icarus when available,
otherwise the installed tools. It generates the program header, builds the
shared library and runs three scenarios. The result defaults to
`demo/rtl/build/results.json`; use `--output path.json` to select another path.

The JSON records tested source hashes, generated-program hash, test outcomes,
host counters, observed wire events and halt/resume ordering. The runner fails
if a source changes while the tests run or any scenario is missing.

The ctypes callbacks use cocotb's `bridge`/`resume` adapters. Every C `delay_us`
advances 20 real RTL cycles per microsecond. Each GPIO write consumes one
additional 50 ns core clock, keeping a continuous 20 MHz clock. This host-write
cost is a declared model value, not measured Pico timing. GPIO writes reach the loader's
actual data, command, request and reset inputs. GPIO reads use the output
snapshot from the last simulator advance; the bridge prevents simulator time
from progressing concurrently with native code. Dedicated output-enable and
input resolution logic lets the RTL hold SCL low after the controller releases
it. No internal RTL state is read.

The SWD peer extends the existing independent edge decoder with the SWJ
selection sequence and eight idle clocks. It checks request/data parity,
turnaround ownership, posted AP reads and the declared register subset. The
I2C fixture drives a valid address/data sequence at nominal 100 kHz and waits for
the resolved SCL input before advancing. Its ACK-only peripheral and observed
wire bits are explicit digital models.

The scenarios check:

1. A correct application has phase 2 and a low completion marker while held,
   resumes before SCL release, and completes the byte ACK and STOP afterward.
2. A deliberately faulty application reports phase 3 and raises its marker
   early. The C host detects the application mismatch and still resumes and
   releases the transaction.
3. A bad SWD response parity after the halt request makes the C host reset the
   engine, immediately releasing its outputs. It retains the report that the
   target might still be halted.

The target firmware's Cortex-M3 instructions are **not executed**. RAM phase,
halt response and completion are declared MCU behaviors in the peer. These
tests validate the C host's interaction with the RTL and that digital model.
They do not establish real MCU halt latency, AP behavior, analog signal timing,
physical clock stretching, or recovery of a physical target after failure.
