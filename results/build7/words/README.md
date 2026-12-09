# Four-engine word test

Run `python3 -B results/build7/words/check.py` from the repository root. The [checker](check.py) compares saved recordings offline. It needs only Python 3.11 or later. The quick review kit runs the same check.

| What the host saw | Matching records |
|---|---:|
| Writes | 93,888 |
| Clock advances | 188,324 |
| Reads | 234,720 |
| Shutdown acknowledgment | 1 |
| **Total exchanges** | **516,933** |

The first three rows produced 516,932 ordinary replies. The final command returned `BYE`. The gate simulator's initial `READY` greeting is outside the count. These exchanges include program loading and readback, so the total does not measure protocol transactions.

The [archive](captures.zip) contains the RTL request and reply log (`transport.jsonl`), the gate stimulus and replies (`requests.txt` and `gates.txt`), and both pin traces. The gate reply file ends at `BYE`, omitting the simulator's subsequent file-location diagnostic. The two CSV files match byte for byte across 260,918 cycles. Each row records the dedicated outputs, bidirectional outputs and their output enables.

The [qualification record](../qualification.json) identifies both original summaries by SHA-256. The [RTL summary](rtl.json) covers all four engines. The [gate summary](gates.json) binds the replay to the selected netlist and records the transport, response and pin hashes. This was a 50 MHz functional simulation with modeled SRAM and no propagation delays.

See the [test instructions](../../../experiments/build7/README.md#clocking-and-host-contract), [word test](../../../experiments/build7/words.py) and [gate replay](../../../experiments/build7/replay_words.py) for how the recordings were made.
