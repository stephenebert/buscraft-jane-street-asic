# Two-engine flexibility prototype

This experiment produced the selected **`flex-v2`** submission design. The
qualified RTL is copied unchanged to `src/flex_*.v`, and `info.yaml` selects
`tt_um_stephen_ebert_flex`. The original `legacy-v1` circuit and source-bound
reports remain preserved. Use the explicit `flex-v2` profile in host tools;
see [the interface guide](../../docs/flex-migration.md) and
[current release instructions](../../demo/submission/FLEX-README.md).

The decision and rejection criteria remain frozen in [plan.md](plan.md).
“Candidate” and “accepted design” below name the two circuits as they were
compared during that experiment; they do not change the current selected top.

| Resource | Accepted design | Candidate |
| --- | --- | --- |
| Independently executing engines | 1 | 2 |
| Writable instructions per engine | 64 × 16 bits | 128 × 16 bits |
| Total instruction storage | 1,024 bits | 4,096 bits |
| Protocol pins | 4 | 8, in two fixed groups of 4 |
| Host interface | Byte data plus control on bidirectional pins | Nibble data and control on dedicated input/output pins |
| Core clock target | 20 MHz | 20 MHz; extracted timing passes at three configured corners |
| Allocation | Official CMOS5L 6×4 | Same 6×4 outline; full flow and local official precheck pass |

The useful change is independent execution. A wait or debugging pause on one
engine need not interrupt a separate serial link. A stopped engine can be
reprogrammed while its peer continues running. Fixed pin ownership avoids
cross-engine contention; it also means that a single program still controls
only four pins. There is no crossbar, shared instruction memory, FIFO, DMA or
hardware event channel between engines.

The repaired interrupt trigger still occupies 64 words. In this candidate it
leaves 64 words free in its own engine, plus a separate 128-word engine for
another task. Merely enlarging the old memory would leave both tasks sharing
one program counter; duplicating the old 64-word engine would leave the trigger
without room to grow. This candidate addresses both limits without changing
the existing instruction timing. It costs substantially more area and loader
traffic: an original byte command now takes three request/ACK exchanges.

The simultaneous demonstration uses 64 words for the trigger and 101 for a
diagnostic UART message: 165 of 256 words, leaving 64 in engine 0 and 27 in
engine 1. Capacity is local to each engine; those spare words are not a shared
allocation.

```mermaid
flowchart LR
  Host["Host: dedicated ui/uo pins"] --> Loader["Request / ACK and engine selection"]
  Loader --> A["Engine 0: 128 words\nPC, registers, watchdog"]
  Loader --> B["Engine 1: 128 words\nPC, registers, watchdog"]
  A <--> P0["uio 0–3"]
  B <--> P1["uio 4–7"]
```

## Compatibility and limits

Previously valid 64-word instruction encodings keep their meanings. JMP and
LOOP gain target bit 6; JPIN stores its new target bit in instruction bit 9,
preserving the original pin/value fields. Fetch beyond word 127 faults.
Previously reserved extended encodings now have defined meanings, so this is
not compatibility for every possible malformed old image. CLEAR before loading
a replacement image; otherwise valid words from a larger old image may remain.

The physical host interface changes. The legacy board profile and its recorded
pin traces cannot be applied directly to this top. See [the transport contract](plan.md)
for pins, framing and status. Engine selection, command and nibble are bundled
data: keep them stable before REQ until ACK. Read status before changing the
selected engine, because status follows that selection rather than a latched
response ID. A controller must serialize requests on the shared host interface.
This does not serialize the engines' execution.

The legacy Pico startup profile actively drives three UIO pins that now belong
to the engines. The migrated `flex-v2` board profile releases **all eight UIO
pins** from the Pico, uses UO0 for ACK and decodes the new status bits. Do not connect
this candidate using the old startup or wiring profile. Both engine handles
must share one host transport and one request-toggle state.

The extra host exchanges matter during a paused, host-assisted transaction.
Recheck its watchdog and external-device deadlines through the new adapter;
the old host-latency results do not carry over. An already armed autonomous
trigger keeps its instruction timing and does not incur these exchanges.

Reset capture and output masking retain the original structure. Physical
deselection removes power: perform controlled startup, reload both required
programs and explicitly start them after reselection. The core clock must
continue during loader handshakes and armed watchdog waits.

Discard the host transport object after any reset, deselection or power loss,
even if no timeout occurred. A one-bit ACK cannot detect every interruption:
reset forcing ACK low can look like completion of a request whose value is low.
Establish reset, create a fresh transport, then reload the required programs.

Independent engines and larger memories are established architecture choices.
This work seeks better flexibility for our application, not a claim that these
mechanisms are novel or superior to other competition entries.

Comparisons with other designs must use this candidate's own evidence. In
particular, the accepted design's previously reported area savings and host
latency measurements do not apply to this larger circuit and new transport.
The [candidate results](../../results/flexibility_prototype.json) describe this
revision. Two engines and more memory improve our flexibility, but
do not add configurable pin ownership, FIFO streaming or shared events.

## Reproduce the digital checks

From the repository root, with Python 3 and Icarus Verilog available:

```sh
python3 experiments/flexibility/run.py --output build/flexibility-rtl-local
python3 experiments/flexibility/check_controls.py --output build/flexibility-controls-local
python3 experiments/flexibility/check_host.py --output build/flexibility-host-local
python3 experiments/flexibility/check_isa.py --output build/flexibility-isa-local
```

These commands default to the historical fixed-bank `flex-v2` top. In
particular, the retained eight-case ISA record belongs to that profile; its
core is byte-identical to the current core, but its top-level routing differs.
For a new ISA run on current `src/flex_*.v`, use
`check_isa.py --hardware-profile flex-v3 --output build/routing-isa-new`.
This explicit selection does not relabel the older record.

Use fresh output directories. `--iverilog` and `--vvp` select explicit tools
when they are not on `PATH`. The runner writes the generated programs, source
snapshots, tool and source hashes, compile and simulation logs, decoded results
and both UART pin traces. It checks the actual received SPI/I2C values as well
as comparing the four legacy examples against the preserved RTL.

For cell-level replay, add `--netlist path/to/netlist.v` and two `--cell-model`
arguments for the matching CMOS5L UDP and standard-cell Verilog models. This is
a functional replay without SDF delay annotation. Static timing is a separate
qualification step.

`host.py` provides a shared `Link` and two engine views. The caller supplies UI
write, UO read and clock-wait callbacks after controlled startup. Engine views
can replace a program, start, stop, resume, read status and snapshots, and set
paused TX, PC and loop-count values. Complete images and arguments are checked
before pin I/O. An ACK timeout invalidates the link; it never silently resets
both engines. Serialize complete operations across callers.

`check_host.py` runs that Python adapter against public RTL pins through a
small Icarus bridge. The migrated Tiny Tapeout SDK adapter packages this transport and tests it
through public RTL pins; the Linux host bridge binds the profile and engine
in its arming receipts. These are digital integrations, not a connected board.

`isa.py` provides a 128-word label assembler and the extended JMP, LOOP and
JPIN helpers. It reuses the unchanged nonbranch instruction helpers. New
programs can explicitly import this module and pass `program.words` to an
engine's `replace` method. General protocol generators and timing
tools now accept the explicit `flex-v2` profile. Their default remains the
original 64-word contract.

`map.py`, `physical.py` and `precheck.py` describe the local qualification route;
run each with `--help` for its inputs. The physical/precheck helpers use the
retained, pinned PDK and official tools, and require those cached assets. They
are not a fresh-machine dependency installer. The full-flow command is recorded
in the physical preparation receipt; preparation by itself never runs the flow.

## Verification

The [source-bound result summary](../../results/flexibility_prototype.json)
records the measured outcomes. [Compact raw receipts](../../results/flexibility_evidence/README.md)
are checked in with their original hashes; large build outputs remain local. Digital
checks pass: 32 directed cases, 11,610 public-port assertions and an identical
engine-1 pin/OE trace over 16,000 cycles with and without peer activity. The
independent UART decoder recovered `IRQ READY\r\n` from a 101-word program.
The same cases passed cell-mapped replay and a clean Git source export. Two
deliberately incorrect RTL variants were rejected; a separate control also
confirmed that changing a source file during a run invalidates its result.

The actual Python loader also passes eight integration cases: it loads the
64-word trigger and 101-word UART program, preserves 16,000 cycles of peer UART
output during local control and reprogramming, reads a received byte, exercises
paused register writes and handles a stuck ACK. Sixteen malformed arguments are
rejected before I/O, and two deliberately broken adapter variants are rejected.

Assembler verification adds six generated programs executed through that host
adapter into RTL, including targets at words 70 and 127 and four conditional
branch cases. All 640 legacy branch encodings match the old helpers; 12 invalid
assemblies are rejected before I/O. Dropping JPIN's new address bit sends one
test to the wrong PAUSE and is caught by its wrong public pin values. Boundary
test padding is not counted as an application-capacity demonstration.

The repaired layout passes extracted static timing at all three configured
CMOS5L corners at 20 MHz. Worst hold slack is +0.146787 ns; worst setup slack is
+25.405470 ns. Each corner reports zero setup, hold, fanout, slew and capacitance
violations, with zero filtered unannotated nets. Its routed netlist also passes
the same 32 functional cases, with all three public traces identical to RTL.
The complete physical flow and the unchanged final-metrics checker pass, with
zero Magic DRC, LVS, routing DRC and antenna errors. The final exported netlist
is byte-identical to the circuit used for that replay. The separate official
Tiny Tapeout precheck also passes all nine named checks, including CMOS5L
KLayout DRC, with no errors, failures or skips. This uses the pinned native
ARM64 environment; it is not a new hosted x86-64 CI result.

The larger design exposed two physical problems that were absent from the
smaller release:

* The default clock tree created eight branches with 16 loads each, exceeding
  the clock buffer's limit of eight. A 100 µm clock-buffer spacing strategy
  inserted the missing intermediate buffering.
* Route-related optimization sped up one short loader-data path. The resulting
  fast-corner hold slack was −0.007188 ns. Enabling post-global-route timing
  repair with a 0.15 ns hold guard resolved it in the next extracted analysis.

Those unsuccessful layouts and both repair diagnostics are retained. The clock,
6×4 outline, electrical limits and zero-violation acceptance were not relaxed.
After repair, standard cells occupy about 560,082 µm², or 62.1% of the core.
This includes timing and clock buffers absent from the preliminary mapping
screen; it does not imply that the remaining area can freely accommodate more
logic. These results apply to the pinned tools and PDK; they do not establish
manufactured-silicon operation or replace the shuttle's final acceptance.
The flow uses the retained generic timing constraints. It does not qualify
package or board timing, and the limited power analysis does not establish
power integrity. In-flow KLayout DRC is disabled in the retained configuration;
the separate official precheck supplies that check.

![Flow-generated candidate layout preview](../../results/flexibility_evidence/flexibility-physical-05/layout-preview.png)

*Placed-and-routed candidate preview from the flow, within the
1,289.28 × 710.64 µm outline. This is a layer rendering, not a chip photograph
or an area-utilization measurement.*

`run.py` drives only public Tiny Tapeout ports. It is intended to check extended
addressing, loader faults, isolation and unchanged firmware against the
preserved baseline. Its application sends a complete diagnostic UART message
from more than 64 words while the other engine runs the existing repaired I2C
trigger and undergoes pauses, faults and reprogramming. An independent pin
decoder must recover the message, and the UART trace must match its isolated
execution. The message could also be streamed with host assistance on a smaller
chip; the demonstrated benefit is autonomous capacity plus independent timing.

`map.py` maps complete tops with live writable memories into the same installed
CMOS5L library. It does not specialize either chip for the demonstration.
Commands, snapshots, hashes and failed attempts stay in fresh output directories.
The preliminary 60% area screen is a routing-budget heuristic; it is not a
physical fit, clock-frequency, power or manufactured-silicon result.

The physical flow and local official precheck pass. Controller, Linux, timing
and reviewer migrations have separate candidate receipts described in the
[migration guide](../../docs/flex-migration.md). The original release remains
reproducible from its frozen commit. Historical host latency, area comparisons
and single-engine application traces are not evidence for the larger circuit.

The current release selects the qualified two-engine sources and pinout. Its
release check binds the promoted source copies and configuration to the
retained physical inputs; it does not claim a new physical-design run.

## Recorded migration acceptance requirements

The following requirements guided the completed migration. Its separate
[component receipts](../../results/flexibility_migration.json) record the
executed checks and limits. Keep the two designs as explicitly different hardware
profiles. A controller must reject an incompatible profile before driving
pins; changing a capacity constant is not a migration.

* **Board adapters:** update `demo/asic-startup/startup.py` and
  `demo/asic-bringup/{loader,continuous}.py`, together with the SDK-shaped
  fixtures and independent audits in `experiments/asic_board_loader` and
  `experiments/continuous_board`. Require zero Pico drive on all UIO pins,
  shared host request ownership, correct selected-engine status and a new
  transport after reset. Test stopped-clock loading and continuous-clock
  arming/control on both engines. Update the corresponding wiring guides.
* **Linux applications:** migrate source selection, loading and public-pin
  audits in `experiments/linux_integration` and `experiments/race_window`.
  Preserve the actual kernel and driver variants. Require the existing
  before/late/no-event outcomes and boundary sweep, with event placement
  independently checked on the candidate pins. In
  `experiments/linux_host_bridge/host.py`, bind receipts to the new profile and
  selected engine before ARM; remove assumptions about the old raw status bits.
* **OCaml workflow:** add explicit candidate backend selection through
  `tools/qualify_trigger.py` and `experiments/recipe_preflight`, including its
  generated bench and independent audit. The OCaml client delegates to this
  backend; it does not itself encode the ASIC pinout. Retain the good firmware's
  120/120 outcomes and the old short-read image's 96/120 rejection, plus invalid
  input controls, against the candidate circuit.
* **Timing tools:** migrate `tools/{program_timing,spi_timing_contract}.py`
  and their public-pin replay backends to an explicit candidate ISA. Verify
  legacy equivalence and JMP/LOOP/JPIN targets above 63, word 127 and invalid
  fetches. Reject a deliberately lost high target bit. Do not blindly replace
  every `64`: some occurrences describe GPIO ABI sizes, time limits or the
  exact unchanged trigger image.

The final release binds reviewer receipts and submission metadata to the
selected top and source hashes. Host/assembler tests are not substitutes for
the separately recorded application checks.
