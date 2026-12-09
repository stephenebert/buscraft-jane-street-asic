# Recognize a driver race after unrelated bus traffic

The new 61-word program stays armed through the seven declared traffic
prefixes, then emits one event at a selected edge of the target register read.
The old demonstration required the target transfer first. This implementation
removes that restriction for the tested cases without changing the ASIC.

Both our program and a capable Tempo implementation pass the 112-case frozen
qualification. That is a correctness tie. Our candidate uses 976 instruction
bits; Tempo uses 1,656 bits across two engines. Tempo responds faster in this
test, at its documented 50 MHz versus our 20 MHz. These are properties of the
tested implementations, not optimal-program, chip-area or overall rankings.

Both also pass the corrected 84-case native-driver gate. All paired outcomes
match: the original handler loses the event, the intermediate fix leaves the
IRQ pending and mutex held, and the complete fix delivers the event. The
independent observer verifies actual clock phases and 336 register reads per
engine. See the [review](../../docs/archive/notes/robust-trigger-review.md) and
[result receipt](../../results/robust_trigger.json) for the complete comparison.

## Declared scope

[plan.json](plan.json) was frozen before either compiler was implemented. Its
SHA-256 is `9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b`.
The matrix crosses seven prefixes, two recipes, two bus cadences, two input
phases, and target present/absent. The prefixes include another address, another
register, address or pointer NACK, STOP after address ACK before the pointer,
and repeated START to another address. Distractor data deliberately resembles
target address/pointer bytes. Every no-target case must emit zero events.

The bus is initially idle, single-controller and digitally ideal. The
qualification generator supplies external SDA/SCL levels; this first stage
does not run a peripheral or driver. The independent observer reconstructs
START/STOP, addresses, pointer bytes, data, ACK/NACK and edge times from the
actual resolved public pins. An event must fall after the configured falling
edge and before the next rising edge. It also checks raw CSV/JSON equality,
source and loaded-image identities, pin ownership and constant host controls.
Nine deliberately corrupted records are rejected.

This covers one declared prefix followed by the target or an idle ending. It
does not establish arbitrary streams, mid-byte abort recovery, arbitration,
analog timing or manufactured hardware. The current firmware drives only P2
and emits a rising edge. Its watchdog is 4,095 × 256 clocks, or 52.416 ms at
20 MHz, from program initialization; it does not promise indefinite arming.
Our supported parameter bounds exceed the two example recipes, but untested
parameter combinations are not qualified by this matrix.

## Reproduce qualification

Use Python 3, Git and local Docker on the tested Apple-silicon/Linux ARM64 setup.
Prepare the existing pinned reviewer image if it is not already available:

```sh
robust_docker_host="unix://$HOME/.docker/run/docker.sock"
docker --host "$robust_docker_host" build --platform linux/arm64 \
  -t protocol-emulator-reviewer:autonomous-v4-arm64 demo/reviewer
python3 experiments/robust_trigger/prepare_sources.py \
  --output build/robust-trigger-tempo-sources
```

Preparation downloads dependencies. The source helper fetches five public Tempo
files at [revision 65e0a742](https://github.com/satyaammu93/jane-street-asic-2026/tree/65e0a742c1f91ac730c137afea5e154287267d67/protocol_emulator)
and verifies every byte against [source-lock.json](source-lock.json), including
its license. It refuses an existing directory. The following simulations use
the immutable local image ID, run with networking disabled and select new
output directories:

```sh
python3 experiments/robust_trigger/run.py --implementation ours \
  --docker-host "$robust_docker_host" \
  --output build/robust-trigger-ours-review
python3 experiments/robust_trigger/audit.py build/robust-trigger-ours-review \
  --output build/robust-trigger-ours-review/audit.json
python3 experiments/robust_trigger/run.py --implementation tempo \
  --docker-host "$robust_docker_host" \
  --tempo-source build/robust-trigger-tempo-sources \
  --output build/robust-trigger-tempo-review
python3 experiments/robust_trigger/audit.py build/robust-trigger-tempo-review \
  --output build/robust-trigger-tempo-review/audit.json
```

The commands above use the home-relative Docker Desktop socket on the tested
Mac. Set `robust_docker_host` to another absolute local `unix:///...` socket if
needed, using the same value for image construction and both runners. Without
the option, the runners select the home Docker Desktop socket when present,
otherwise `/var/run/docker.sock`. `--image` selects another existing local
ARM64 image with the same required tools. Other hosts have not been validated.
Each output retains the frozen
plan, source snapshots, exact loaded words, generated public-port bench, raw
CSV, normalized observations, tool logs and runtime identity. Existing output
directories are refused. Simulator completion alone is not a passing audit.

## Reproduce the native driver gate

Run and audit qualification first. Fetch the complete historical Linux source
files and GPL license using the checked-in hashes and primary URLs:

```sh
python3 experiments/robust_trigger/prepare_native_sources.py \
  --output build/robust-trigger-native-sources
python3 experiments/robust_trigger/native_gate.py --implementation ours \
  --docker-host "$robust_docker_host" \
  --source-cache build/robust-trigger-native-sources \
  --qualification build/robust-trigger-ours-review \
  --qualification-audit build/robust-trigger-ours-review/audit.json \
  --output build/robust-trigger-native-ours-review
python3 experiments/robust_trigger/native_audit.py \
  build/robust-trigger-native-ours-review \
  --output build/robust-trigger-native-ours-review/audit.json
python3 experiments/robust_trigger/native_gate.py --implementation tempo \
  --docker-host "$robust_docker_host" \
  --source-cache build/robust-trigger-native-sources \
  --qualification build/robust-trigger-tempo-review \
  --qualification-audit build/robust-trigger-tempo-review/audit.json \
  --output build/robust-trigger-native-tempo-review
python3 experiments/robust_trigger/native_audit.py \
  build/robust-trigger-native-tempo-review \
  --output build/robust-trigger-native-tempo-review/audit.json
```

Each engine must complete all 84 cases: seven prefixes, three unchanged native
handler excerpts, two bus cadences and two phases. The runner requires the
passing independent qualification receipt and uses that exact MCP firmware.
Native controller steps use a fixed clock epoch; the observer decodes actual
data and ACK edges to check the requested phase. The first native fixture
applied the offset twice and failed that coverage check. Its preserved runs
and provisional audits do not qualify the corrected fixture.
This is local CPU work; on the tested laptop the native suites take minutes,
with Tempo taking longer to simulate because of its faster project clock.
Simulator wall time is not a chip-performance metric.

The fixture first replays externally supplied wire levels with the
preconstructed MCP peer disconnected. It connects the same peer at idle,
checks its full state is unchanged, and then couples it to the controller and
native handlers. No host write or reset occurs across that handoff. The peer
does not produce the prefix's foreign-address or NACK replies. The C handlers
use explicit transport/mutex/service shims; this is not a running Linux kernel.
The full upstream sources, unchanged excerpts, notices and GPL license remain
beside the compiled native programs. The chip firmware contains no Linux code.

The native launcher follows the existing builder's GPL-2.0-only license; its
full text is retained in [LICENSE.GPL-2.0](LICENSE.GPL-2.0). This does not change
the production RTL or recipe licensing under the repository's
[Apache-2.0 license](../../LICENSE). The downloaded Tempo sources retain their
own Apache-2.0 license and original headers.

## Recipe and implementation

`program.firmware(recipe)` produces a public-ISA program. For example, the
original MCP read uses:

```json
{"id":"mcp","address":32,"pointer":14,"data_byte":1,
 "fall_in_byte":3,"output_pin":2,"output_level":1}
```

Data-byte indices start at zero and data-edge indices at one. The ninth ACK
clock is accounted for automatically. The compiler receives only the recipe,
never the test's prefix, cadence, phase or expected outcome. Each recipe's exact
same image runs every associated case.

Our firmware uses a START search, recovers on mismatch/NACK and explicitly
observes STOP during the pointer's first high phase. Tempo uses its unchanged
public assembler and two documented engines: one watches START/STOP; the other
parses the transaction and generates the event. Both engines and their ordinary
tools were allowed. [Loom already supplies recovery firmware](https://github.com/thomasgilbert481/tt_um_loom/blob/fdaa854700d72615ca91ea426a8fd3ba22a669df/firmware/i2c_slave_eeprom.loom);
bus recovery is not claimed as a new primitive.

The original 57-word application, reviewer package, production RTL and physical
evidence remain unchanged. See the [review](../../docs/archive/notes/robust-trigger-review.md)
for results and the distinction between recognition and native-handler evidence.
Neither a smaller
candidate image nor these correctness results establish less developer effort
or a higher chance of selection by Jane Street.
