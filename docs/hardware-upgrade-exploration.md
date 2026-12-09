# Hardware upgrade candidates

These experiments are isolated from Buscraft's released circuit. Production
RTL and the frozen baseline `39baefd6d366a2acd9d109141b951e8599530738` are
unchanged. The supported release remains 20 MHz. Neither candidate is a new
qualified release.

## Faster operation

The [speed experiment](../experiments/hardware_speed/README.md) runs the
frozen circuit at 20 and 40 MHz. Public-pin observations show SPI increasing
from 312.5 to 625 kHz and UART from 156,250 to 312,500 baud with unchanged
instruction counts. Six scenarios exercise both engines, with 24 SPI
transactions and 52 uninterrupted complete UART frames. A fresh static timing
replay of the existing routed circuit passes three corners at 25 ns, with
minimum setup slack of +1.681610 ns under the same absolute 10 ns I/O budgets.

The experiment also keeps a real migration failure: a 75 us host pause exceeds
the faster clock's unscaled watchdog budget. Doubling the timing operands
restores the intended wire rates and deadline. The maximum representable
watchdog duration still falls from 52.416 to 26.208 ms at 40 MHz. Controllers
and application recipes must account for this before a release clock changes.

## Computing replies from incoming data

The [byte-operation candidate](../experiments/hardware_extension/README.md)
adds one eight-bit accumulator per engine, XOR and addition from RX, configurable
left/right CRC bit steps, and copies into TX or RX. Existing loader commands,
pins, routing and 128-word instruction stores stay unchanged. Existing valid
instruction encodings keep their cycle counts; 772 previously reserved
encodings deliberately acquire new meanings.

The application receives changing payloads through SPI pins and emits a
computed checksum or CRC byte. Firmware contains the algorithm and payload
length, not a precomputed response. It needs no host service between bytes.
The sum program occupies 39 words and the CRC program 47, beside an unchanged
11-word UART program. This is a controlled fixed-length SPI fixture, not a
complete sensor model or a general SPI target with abort recovery.

A subsequent [firmware-only experiment](archive/notes/checksum-spi-recovery.md) adds abort
recovery to those computed replies, within the same instruction store, and
tests fresh transactions while the other engine runs UART.
The [routed replay](archive/notes/checksum-routed-replay.md) then compares fresh RTL and
retained routed logic at 40 MHz, including interrupted transfers, selected-clock
stalls and isolated UART references.

Same-library whole-chip synthesis estimates a **0.91% area increase**:
18,298 cells for the baseline versus 18,354 for the candidate. The declared
resource screen allowed at most 5%. This is a useful preliminary result, not
proof of routed fit. The frozen layout uses about 64.3% of its core area.
The later [40 MHz physical experiment](hardware-candidate-40mhz.md) checks
the candidate's own implementation, timing and routed behavior.

The CRC operations are conventional. Their value here is making data-dependent
protocol firmware practical in the small instruction store. They do not add
FIFOs, DMA, more program memory, CRC-16/CRC-32 support or a complete USB/CAN
implementation. Those remain separate design choices.

The chosen CRC polynomials have practical uses: [SMBus packet error checking](https://smbus.org/specs/SMBus_3_3_1_20241020.pdf)
uses the polynomial encoded as `07`, and [Maxim 1-Wire CRC](https://www.analog.com/en/resources/technical-articles/understanding-and-using-cyclic-redundancy-checks-with-maxim-1wire-and-ibutton-products.html)
uses `31` (`8C` in reflected form). The new SPI fixture tests the computations;
it does not claim to implement either complete bus protocol.

## Verified prototype results

The original study kept source snapshots, tools, commands, logs, observations
and deliberate failures in `hardware_upgrade_20261028.json` and
`hardware_upgrade_20261028_evidence.tar.gz`. This checkout includes the
summary below and omits those two files.

| Check | Observation |
| --- | --- |
| New core operations | 7,428 RTL cases at the original 50 ns fixture period, including arithmetic, CRC direction, malformed operands and watchdog priority. |
| Changing-payload application | 45 cases and 1,278 payload bytes at each of 20 MHz RTL, 40 MHz RTL and 40 MHz mapped functional simulation. |
| Peer UART | 582 complete frames and 746,916 cycle comparisons with an isolated peer in each application run. |
| RTL versus mapped output | Computed-response CSVs and UART bit traces are byte-identical across all three application runs. |
| Legacy compatibility | 259,056 decoder cases, 256 mixed programs and five boundary controls; 8,520,121 compared cycles. |
| Deliberate incorrect behavior | Wrong addition and missing CRC feedback fail the application check; broken legacy OUT fails the compatibility check. |

The mapped run executes the core unit cases on RTL at a fixed 50 ns period and
only the 45 application cases on mapped cells at the selected 25 ns period.
Legacy comparison covers all unchanged encodings in four
reachable seed states plus finite mixed programs; it is not a formal proof of
every reachable state. Synthesis has no routed interconnect. Its 25 ns simulated
clock does not establish 40 MHz timing closure for the new circuit.

Reproduce the application and the two independent screens with installed tools:

```sh
python3 experiments/hardware_extension/run.py \
  --iverilog /path/to/oss-cad-suite/bin/iverilog \
  --vvp /path/to/oss-cad-suite/bin/vvp \
  --clock-period-ns 25 --output build/byte-ops-fresh
python3 experiments/hardware_extension/compatibility.py \
  --tools /path/to/oss-cad-suite/bin --output build/byte-compatibility-fresh
python3 experiments/hardware_extension/map.py \
  --tools /path/to/oss-cad-suite/bin --pdk /path/to/pdk \
  --output build/byte-mapping-fresh
```

The byte-operation runner also accepts `--netlist` and repeated `--cell-model`
arguments for mapped functional replay. The retained command records identify
the two PDK model files and exact mapped netlist used here. The separate
[speed guide](../experiments/hardware_speed/README.md) covers fresh timing and
SPI/UART execution on the frozen circuit.

## Adoption gate

Keep the released circuit available while evaluating these changes. The
[fresh physical experiment](hardware-candidate-40mhz.md) uses the candidate's
own placement, routing, timing and routed replay; it does not inherit the
frozen circuit's result. A later [timing-margin study](hardware-margin-40mhz.md)
improves worst setup slack from 0.039 to 1.499 ns without changing the RTL or
relaxing the constraints. All nine official layout prechecks passed.
The separate [controller and Linux migration](clock-profile-40mhz-results.md)
checks an explicit 40 MHz profile, including the shortened watchdog window.
The supported release remains 20 MHz. The later
[assembler and application migration](archive/notes/byte-operations-and-40mhz-applications.md)
adds explicit byte-ISA support and tests the MAX31855 Linux, stalled-host
recovery, SPI recovery and JTAG paths. It preserves each application's external
timing contract and does not promote the candidate to the default.

No SDF-annotated application simulation, board operation or silicon measurement
is added by these experiments. The isolated branch gives us a concrete upgrade
to evaluate without replacing the established release evidence.
