# Sources and assumptions for the board-delay experiment

Reviewed October 4, 2026 (October 5 UTC). This note supports a **conditional
timing-feasibility experiment**, not physical-board acceptance. It separates
published component requirements, calculated lumped-RC behavior and assumed
chip/interface delays. No component, PCB or fabricated ASIC was measured.

## MCP23017 requirements

The [current manufacturer datasheet, DS20001952E](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP23017-MCP23S17-16-Bit-IO-Expander-with-Serial-Interface-DS20001952.pdf)
was reached from the [MCP23017 product page](https://www.microchip.com/en-us/product/MCP23017).
The following values concern Standard-mode operation; faster-mode values must
not be substituted to qualify this fixture.

| Requirement | Bound | Reference |
| --- | ---: | --- |
| GPIO/SDA/SCL guaranteed low/high input levels | at most 0.2 VDD / at least 0.8 VDD | Table 1-1, p. 4 |
| SCL high / low duration | at least 4.0 / 4.7 µs | Table 1-3, pp. 6–7 |
| SDA/SCL rise / fall duration | at most 1,000 / 300 ns | Table 1-3 |
| Repeated-START setup / START hold | at least 4.7 / 4.0 µs | Table 1-3 |
| Data setup / input hold | at least 250 ns / 0–3.45 µs | Table 1-3 |
| STOP setup / bus-free interval | at least 4.0 / 4.7 µs | Table 1-3 |
| Output valid after clock low, TAA | at most 3.45 µs | Table 1-3 |
| Bus capacitance | at most 400 pF | Table 1-3 |
| GPIO input change to register-valid | at most 450 ns | Table 1-5, p. 10 |
| Event to active INT / INT disable | at most 600 / 600 ns | Table 1-5 |
| RESET low pulse | at least 1 µs | Table 1-2, p. 5 |

GPA7 and GPB7 are output-only: configure direction bit 7 to output
(p. 1; §3.5.1, p. 18). Reserve these pins, leave them unconnected, and establish
their direction before the trial. The prior Linux matrix did not perform that
configuration. GPIO/INTCAP reads clear the corresponding interrupt after the
last data bit (§3.6.4, p. 25).

For a Linux adaptation, request and hold output handles for GPIO offsets 7 and
15 through the driver. An out-of-band register write could disagree with the
driver's cached direction state. This is a proposed preparation step requiring
its own integration check, not an action included in the saved Linux run.

The 450/600 ns limits do **not** specify a complete, stepwise MCP behavioral
model. In this experiment they bound projected target-register and IRQ arrival
times after the observed stimulus. They neither identify typical delays nor
prove internal serialization behavior. The old full-Linux result uses its
separate ideal digital peripheral model and retains its original scope.

## RC calculation and timing interpretation

[NXP UM10204 revision 7.0](https://cache.nxp.com/docs/en/user-guide/UM10204.pdf)
defines Standard-mode bus timing and its 30%/70% measurement convention.
Keep that convention distinct from the stricter MCP guaranteed-high level.
For a line initially at zero, with ideal release into a resistor R and a
lumped capacitor C, the assumed waveform is:

```text
V(t) / VDD = 1 - exp(-t / (R C))
t(alpha)  = -R C ln(1 - alpha)
t(30% to 70%) = R C ln(0.7 / 0.3) = 0.84729786 R C
t(0% to 80%)  = R C ln(5)         = 1.60943791 R C
```

The following numbers are calculations for the selected **nominal** 4.7 kΩ
resistor, not measured fixture values. C includes all attached pads, traces,
wires, connectors and instrument loading. A real resistor's tolerance and the
actual combined pull-up resistance must be included before hardware use.

| Total C | RC | 30–70% rise | Time to 80% | Remaining high time from a 6 µs release interval |
| --- | ---: | ---: | ---: | ---: |
| 50 pF | 235 ns | 199.115 ns | 378.218 ns | 5.622 µs |
| 100 pF | 470 ns | 398.230 ns | 756.436 ns | 5.244 µs |
| 200 pF | 940 ns | 796.460 ns | 1,512.872 ns | 4.487 µs |
| 400 pF, rejection control | 1,880 ns | 1,592.920 ns | 3,025.743 ns | 2.974 µs |

The 400 pF case fails the selected rise-time gate even though its capacitance
alone is within the device's listed maximum. A digital trigger firing in that
case cannot turn it into an electrically accepted case.

Six-microsecond low/high drive phases provide useful headroom for this bounded
test. At 200 pF, a six-microsecond SCL-release-to-repeated-START interval would
leave only 4.487 µs after reaching 80%, below the required 4.7 µs setup.
The fixture therefore uses **7 µs framing guards**. At the same corner this
leaves 5.487 µs before a subsequent framing change. This is a calculation for
the chosen model; finite falling time and threshold uncertainty must still be
checked from the resulting trace.

Data changes are staged 1 µs after the commanded SCL fall. This avoids making
the SDA and SCL transitions simultaneous in a delayed model, where unequal
paths could manufacture an unintended START or STOP. ACK/data availability
must account for target TAA before the next SCL rise. TAA is an output-valid
deadline at the target pad under the datasheet's load conditions, not a
guaranteed internal drive-switch delay. If the fixture waits a full 3.45 µs
before switching its target drive and then adds a fresh RC delay, it is applying
additional synthetic stress; that sum must not be described as a literal MCP
TAA specification. Bus timing acceptance
must use the physical-line model, not just the controller's desired levels.

The single-pole assumption excludes transmission-line effects, ringing,
leakage, nonzero low voltage, active pull-ups and nonlinear pin impedance.
For a nonzero initial voltage V0, the general equation is
`V(t) = VDD - (VDD - V0) exp(-t / RC)`. Neither equation determines whether an
actual sink meets its low-voltage requirement. A 3.3 V/4.7 kΩ pull-up would
draw approximately 0.70 mA at zero volts; this arithmetic is not a verified
sink-current or noise-margin specification for the assembled setup.

## CMOS5L and demo-board scope

The [official ETR guide](https://tinytapeout.com/guides/get-started-demoboard-etr/)
describes 3.3 V logic I/O. The official CMOS5L I/O library at
[`597570eec556a473d1eedb22c055545d4522f442`](https://github.com/IHP-GmbH/ihp-sg13cmos5l/tree/597570eec556a473d1eedb22c055545d4522f442/libs.ref/sg13cmos5l_io/lib)
contains nominal 3.3 V I/O characterization and 3.0/3.6 V corner files. These
support a candidate 3.3 V fixture; they do not approve an eventual shuttle's
power sequence, package limits, loading or assembled-board interface.

The nominal library's `input_voltage(pad)` values are rail definitions
(`vih=3.3`, `vil=0`), and its propagation tables use 50% timing thresholds.
Those entries must not be interpreted as measured Schmitt thresholds or a
complete noise-margin guarantee. The experiment's threshold and 0–100 ns
propagation sweeps are explicit engineering assumptions, not foundry-certified
pad bounds. Similarly, nominal Liberty drive-strength names do not establish
allowed fixture loading or short-circuit operation.

As a separately identified example, the experimental TTIHP0p4 shuttle pins
[`tt-multiplexer` revision `3e496494ee9f543ec4b84e5e71bdaee25e958ce1`](https://github.com/TinyTapeout/tt-multiplexer/tree/3e496494ee9f543ec4b84e5e71bdaee25e958ce1).
Its `ol2/tt_top/tt_ihp_wrapper.v` selects drive-strength bits `10`, and
`rtl/tt_ihp_gpio.v` maps that selection to CMOS5L 30 mA bidirectional/output
cell variants. This is evidence about that historical wrapper, not a binding
assignment for the competition's final shuttle.

The [general Tiny Tapeout GPIO page](https://tinytapeout.com/specs/gpio/)
explicitly names SKY130 pads. Its 4 mA and 33/66 MHz figures must not be used
as CMOS5L specifications. Our existing positive block STA and functional
routed replay do not include a final integrated pad/package/board timing
model. The final shuttle interface still has to close that gap.

The Linux fixture's `IOCON=0x08` means push-pull active-low INT. A second
physical interrupt source cannot simply share that wire. Use compatible
external combining logic, or separately configure and requalify an open-drain
IRQ arrangement. The virtual IRQ combiner is not a circuit diagram. See the
[board integration contract](board-integration-contract.md) for pin ownership
and the separate physical adaptation requirements.

## Source identities

The following byte hashes were calculated from primary-source HTTP downloads
on October 5 UTC. They identify the reviewed bytes; this note does not bundle
or redistribute the source PDFs. Pinned Git URLs above identify the two source
revisions. The ETR and general GPIO pages were read using the browser tool;
no byte hash is claimed for those live pages. A separate direct ETR download
returned HTTP 403.

| Source | Bytes | SHA-256 |
| --- | ---: | --- |
| Microchip DS20001952E PDF | 2,033,164 | `955825379d383249df4c1784f6598c252ccab121ef3aff6065ec6d8bf0cbc34b` |
| NXP UM10204 revision 7.0 PDF | 750,958 | `dc91f00f65584e06ef36e26c93bf9d91a95fb3c8a1830a9223e53caf678b36af` |
| CMOS5L `sg13cmos5l_io_typ_1p2V_3p3V_25C.lib` | 191,103 | `e6b5adf1ce31db3a0c15e5ca069c62e7d9efb604a710b8f6582700f1721d2d98` |
| CMOS5L `sg13cmos5l_io_slow_1p08V_3p0V_125C.lib` | 190,584 | `0dbb628168f9855eb88aee0d557da25c4cefb8c6b727a496fa2a02fd40da5cdb` |
| CMOS5L `sg13cmos5l_io_fast_1p32V_3p6V_m40C.lib` | 192,484 | `f25da27e4cc0c94ffbce99e0654814a3af48d00c4ec571c9db5915208a7bbe07` |
| TTIHP0p4 mux `ol2/tt_top/tt_ihp_wrapper.v` | 4,373 | `354b488a0d8069db3acdfc88944062ee4754242bdbbeefeabfbe0cfba5ceabd8` |
| TTIHP0p4 mux `rtl/tt_ihp_gpio.v` | 3,047 | `0c4386b7979e992c8e9be5801cf3a6e9659e26f7228009c8be0a0216ccc7f43d` |

Acceptance remains conditional on the experiment's declared envelope. It does
not establish analog signoff, physical Linux timing, manufacturing yield or
measured silicon operation.
