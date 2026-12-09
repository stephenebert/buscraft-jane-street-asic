# Buscraft firmware lab

Open [index.html](index.html) locally. No server, packages or account are
needed. Click **Flip bit 7**. The peer changes from 62 to E2 in hexadecimal.
Engine 0 raises its alarm. Engine 1 independently saves E2 to shared memory.
Move the cursor to find the edge where the alarm first changes. Use
**Restore example** to start over.

Try **Share a word** next. Delete `WAIT 7` and click **Run program**.
Both runs end with AB39 in SRAM. With the earlier read the second engine
keeps 0000 in its word register. The rotating memory grant orders individual
accesses. Software still has to agree on when the value is ready.

The [assembler and machine](machine.js) support four 512-word images.
Use `.engine 0` through `.engine 3` and a separate label space per engine.
The instruction reference in the page lists operands. For example, `SHIFT 2 0 1`
shifts inverted data onto logical pin 2. `RAW` permits all 16-bit words.
Only source text and numbers are parsed. There is no evaluation of entered code.

The lab begins with initialized memory and simultaneous starts. It supplies
the same clock and data stimulus to every engine. It shows logical outputs
before routing, with no automatic loopback. It omits loader transactions,
asynchronous inputs, setup and hold behavior, and gate propagation. A dash
hides the speculative next address on a fault. This is a teaching model.
Use [the production toolchain](../../tools/protocol_program.py) and
[the hardware reference](../../docs/isa.md) to prepare programs for the chip.

## Reproduce

From the repository root, use Python 3.11+ and a recent Node.js (tested with
Node 24). The second command builds a single offline file with script hashes
and network connections disabled by its content security policy.

~~~sh
python3 -B demo/playground/verify.py
python3 -B demo/playground/bundle.py Buscraft-playground.html
~~~

The test compares 15,998 valid instruction spellings against production
encoders, rejects 17 invalid programs and compares every 16-bit word with
the [Python reference](../../test/build7_reference/model.py) from one fixed
state with a memory grant. It also exercises all 256 peer bytes for each
example, checks the CRC against a separate polynomial calculation and
compares 3,328 engine states in 20 timed example runs. The lab's one-state
sweep and [the RTL proof](../../test/build7_isa_proof/) have different scope.
