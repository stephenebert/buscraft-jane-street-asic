# Check a firmware stop/release deadline

Buscraft can check a final instruction image before you load it. The question
is specific: **will this engine stop and release its outputs within my chosen
number of core clocks, even if the device stops responding or I never resume
a pause?** A passing result includes watchdog faults; it does not mean the
transaction succeeds.

This is an opt-in tool. Existing builders, loaders and firmware are unchanged.
Continuous UART transmission and an idle target waiting for its first request
can be intentional. They do not need a whole-program termination certificate.
The command examples retain the frozen hardware profile identifier.

## Try a shipped program

This uses the existing UART receiver without changing its firmware:

```sh
mkdir -p build/timeout-example
python3 - <<'PY'
from pathlib import Path
from tools.protocol_program import uart_rx_program

words = uart_rx_program(128, profile="flex-v3")
Path("build/timeout-example/receive.hex").write_text(
    "".join(f"{word:04x}\n" for word in words))
PY
python3 tools/firmware_timeout.py build/timeout-example/receive.hex \
  --profile flex-v3 --max-cycles 65538 \
  --output build/timeout-example/receive-timeout.json
```

The result is `proven`, with an upper bound of **65,538 core cycles** from
START. At a continuous 20 MHz clock that is 3.2769 ms. The receiver arms the
watchdog before waiting for UART activity. The bound still applies when no
start bit arrives or the host never resumes its final PAUSE.

For a negative control, replace that image's LIMIT word with `e000` (LIMIT 0).
The same check returns `not_proven`: its input wait can now last indefinitely.
The tests retain both outcomes. The unchanged SPI target and master are also
bounded at 65,539 cycles; removing their budgets removes their certificates.
The master is a useful host-loss case: its clocked byte completes, but its final
PAUSE can retain enabled outputs while waiting for a client that never resumes.

The independent RTL run checks this distinction directly: the unchanged
17-word SPI master and its LIMIT-0 copy both transmit `0x55`, verified from
eight observed SCLK rising edges and MOSI. The original faults and releases
at cycle **65,539**. The copy remains paused with output directions `0xd`
through cycle 65,542. The byte alone would not distinguish them.

## What a result means

The input is the **final contiguous HEX image**, containing 1–128 16-bit words.
Each word must have **exactly four hex digits**, including leading zeroes:
write `0000`, not `0`. Short tokens are rejected so a missing digit cannot
silently change the instruction. Whitespace, `#` comments and `//` comments
are accepted; sparse addresses, unknown bits and Intel HEX records are not.
Clear program validity before
loading it: the contract requires exactly these words to be valid and all
remaining addresses unwritten.

| Result | Exit | Meaning |
| --- | --- | --- |
| `proven` | 0 | A conservative bound was found and is no greater than `--max-cycles`. |
| `not_proven` | 1 | No bound was established, or the calculated upper bound exceeds the requested contract. |
| Input error | 2 | The image, profile or arguments are invalid; no certificate is issued. |

`not_proven` is **not a claim that firmware is unsafe**. The program may be
intentionally continuous, or the analysis may include branch combinations
that cannot occur in the real protocol. A calculated upper bound greater than
the request does not prove an actual run takes that long.

The JSON report records the image hash, entry scope, bound, assumptions and
diagnostics. FAULT counts as stopping with output directions cleared. Explicit
TRAP, a zero-counter LOOP or a reachable unwritten fetch is disclosed as a
fault exit, not presented as successful protocol completion. Keep the existing
structural firmware checks and protocol tests as well.

## Entry and host contract

By default the interval starts immediately after START: the first instruction
fetch is cycle 1, and the reset loop counter and watchdog are zero. The engine
must remain enabled and continuously clocked. The only allowed host operation
during the interval is ordinary RESUME, which may be arbitrarily late or absent.
Host PC/count writes, reprogramming and restarts are outside this contract.

`--entry-pc N` with nonzero N checks a **separate instruction-fetch checkpoint**,
not execution from START. There must be no outstanding WAIT or PAUSE at that
boundary. All 256 incoming loop-counter values are considered. A disabled
watchdog is the conservative initial case: an inherited active watchdog can
only stop earlier before the next LIMIT.

For example, the Linux recovery target intentionally waits indefinitely for a
request before arming its transaction budget. A certificate for its first
LIMIT checkpoint would cover only that transaction region. It would not turn
the entire target into a finite program or establish Linux interrupt delivery.

## How the bound is obtained

The checker follows the instruction semantics in `src/flex_core.v`. It tracks
the program counter and exact 8-bit loop counter. Pin and received-byte
comparisons take both outcomes; it does not assume a helpful input sequence.
WAITPIN and PAUSE permit arbitrary stalls. WAIT N takes N+1 cycles including
its fetch. PAUSE needs at least a fetch cycle and a later RESUME cycle before
the next instruction can execute.

Each LIMIT starts a new watchdog interval, including LIMIT 0, which disables
the timer. An armed interval without another reachable LIMIT is bounded even
if it loops or stalls. An unarmed cycle receives no certificate. A repeatable
cycle through LIMITs also receives no certificate because repeatedly renewing
the timer need not meet a global deadline. Finite counted loops are handled
with their actual counter values.

The expiry edge matters. LIMIT 1 loads 256. On the 256th subsequent clock the
core sees watchdog == 1 and faults **before** dispatching another instruction.
A later LIMIT must execute strictly earlier to renew or disable it. Therefore
`LIMIT 1; WAITPIN` has a bound of 257 cycles from START, including the LIMIT
fetch. Several acyclic reloads accumulate their interval bounds; finding one
LIMIT somewhere in an image is not sufficient.

The traversal is iterative and capped at one million state visits. Reaching
that cap returns `not_proven`, never a partial certificate. This is a
conservative static check of the stated core contract, not a new verification
algorithm or a claim about all host software.

## Reproduce the checks

```sh
python3 -m unittest discover -s test -p test_firmware_timeout.py -v
```

The tests include armed and unarmed stalls, a nonblocking infinite loop,
watchdog bypass, repeated reloads, LIMIT 0, the expiry/reload boundary, finite
counter loops, the high JPIN target bit, checkpoint scope, unwritten fetches,
real shipped programs and invalid CLI inputs. Independent RTL fixtures in
[`experiments/firmware_timeout/`](../experiments/firmware_timeout/) exercise the
unchanged core using raw instruction words and externally observed
running/output-release behavior.

The retained run passes **22/22 cases**: 12 bounded certificates and 10
deliberately uncertified controls. Those controls include continuous UART,
which is meant to keep transmitting, and the idle ACK target, which is meant
to wait for its first request. They are intentionally uncertified from START;
these results are not firmware defects. The checker suite passes **29 unit tests**.
The [evidence record](../results/firmware_timeout.json) binds the source,
declarations, public traces and simulator identity. Earlier 20-case observations
remain in the local work record; the archived run adds the two SPI cases.

These bounds assume the clock keeps running. They do not establish pad timing,
Linux wall-clock deadlines, electrical release time or manufactured-silicon
behavior. The RTL checks are functional, without SDF delays.
