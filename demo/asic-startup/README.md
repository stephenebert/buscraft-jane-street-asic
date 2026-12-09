> Every profile requires explicit matching `hardware_profile` and `design_profile`.
> Omitting either fails before I/O. For historical hardware, declare both as
> `legacy-v1` or both as `flex-v2`; neither is a default.
> In `flex-v2`, the Pico releases **all eight UIO pins** and removes their pulls;
> REQ/CMD/data use UI, ACK is UO0. Engine 0 owns UIO0–3 and engine 1 UIO4–7.
> These names are operator declarations, not chip autodetection. The reset and
> clock sequence below is shared; the old UIO0–2 drive mask applies only to legacy.
> For the selected Buscraft design, use the current-profile instructions below.

# Explicit ASIC startup preparation

**Current selected hardware: Buscraft, with explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


This directory provides an **unexecuted-on-hardware** controller sequence and
offline call-trace tests. Importing `startup.py` does not import a hardware SDK,
discover devices, instantiate `DemoBoard`, or access pins. `prepare()` acts only
when explicitly called with an existing board object and delay function.
The `design` argument is the SDK `Design` object obtained from a shuttle project
attribute or `tt.shuttle.get(...)`, not the project's name string.
Nothing here certifies the eventual 2027 CMOS5L shuttle or changes ASIC RTL.

`sources.json` pins the primary sources reviewed on September 28, 2026. The
CMOS5L template branch still matches our imported `b86a2a7`. The template's
`main` branch and IHP26b use SG13G2 and cannot establish CMOS5L pad behavior.
The separate CMOS5L multiplexer branch is current prototype source, not a
confirmed manufactured competition-shuttle integration.

The CMOS5L template describes active-low reset and enable high while powered.
Its test holds reset through ten clock edges. The matching multiplexer source
routes reset and clock through input pads and combinational selection masking;
project enable is selection-derived. It supplies no project-clock reset-release
synchronizer. Consequently, do not assume enable changes or reset release are
automatically aligned to the user clock.

The current demo-board SDK's
[`reset_project()`](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L267-L291)
changes the reset pin level and direction; it does not clock the project. Its
[default first-selection path](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L499-L541) can
stop the clock, pulse reset for 2 ms, release reset, and only then start the
clock. That sequence exposed an integration limitation of the earlier
synchronous-reset baseline. The qualified-reset ASIC captures assertion
asynchronously and resets its core/loader on the first two rising edges after
raw release. Outputs stay masked until the second edge, even if raw reset
was released without a clock. REQ=0 and actual host ownership are still required;
this does not initialize arbitrary floating board inputs.

## Required ownership and sequence

Before a real call, independently confirm the board/shuttle and SDK revision,
correct voltage and selected design, and exclusive controller ownership of
clock, reset, loader inputs and selection. External clocks, reset/clock buttons,
other scripts/interrupt handlers, DIP switches and external drivers must not
override them. On older boards a physical clock button can directly affect the
clock line; software cannot exclude such activity. The operator's two Boolean
declarations in the API do not verify these facts.

The board must already be in `ASIC_RP_CONTROL` mode. Creation/configuration of
that board object can itself access hardware and select a default project; it
is deliberately outside this helper. Use an isolated setup until controlled
reset is established. Do not infer that this helper makes arbitrary power-up
or project-selection output transients safe for attached equipment.

`prepare()` disables the v3.3 software clock-button monitor if present and
automatic project configuration. It asserts reset, stops the SDK clock, retakes
clock output ownership and explicitly drives LOW. This extra ownership step
matters: `clock_project_stop()` puts the clock GPIO into input mode.

The exact source contracts are
[clock stop](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L394-L403),
[clock ownership](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/pins.py#L279-L290),
[direct clock accessor](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L406-L426),
[manual timer disabling](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/manual_clock.py#L50-L80),
and [configuration suppression](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/demoboard.py#L521-L524).
The matching CMOS5L prototype supplies
[combinational input masking and selection-derived enable](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/rtl/tt_mux.v#L289-L318),
with [reset and clock in that input bus](https://github.com/TinyTapeout/tt-multiplexer/blob/3e496494ee9f543ec4b84e5e71bdaee25e958ce1/rtl/tt_user_module.v.mak#L53-L81).
These are pinned source facts, not assurance that a future assembled board
will use the same implementation or that analog timing has been measured.
The additional pin-ownership paths are
[`enable()` calling `disable()`](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/project_mux.py#L513-L534),
[`safe_bidir()`](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/pins.py#L215-L224),
[`begin_asiconboard()` skipping initially high inputs](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/pins.py#L234-L251),
and [the explicit pin-mode setter](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/src/ttboard/pins/standard.py#L56-L64).

It quiesces request/command/data and explicitly establishes and checks all eight
dedicated loader-data pin output modes. `ASIC_RP_CONTROL` mode alone is not
enough: the SDK can leave a pin as an input if it initially reads high.
An observed high data pin is refused, even with the ownership declaration.
The helper drives only the three loader bidirectional inputs, selects the
design with configuration callbacks suppressed, and then restores and checks
the loader latches/directions under asserted reset and LOW clock. This is
necessary because selection calls `disable()` and `safe_bidir()`, making all
bidirectional pins inputs. Only after restoration does the helper issue ten
explicit cycles while reset is low. It releases reset while
clock remains low, waits, supplies three idle cycles, then checks zero status
and ACK with request unchanged. The first two idle edges release the ASIC's
reset qualifier and reset internal state; the third is an additional idle edge.
The ten raw-reset-low cycles remain a compatible conservative sequence.
It leaves the clock **actively LOW**, reset
released, automatic configuration disabled and manual monitoring disabled.
The returned record reports sequencing, not analog validation. It neither
loads a program nor issues START. Later clock start and checked CLEAR/load/START
belong to the caller. Do not restore automatic configuration/clock-button
monitoring until controlled use has ended.

Every helper half-cycle and settling wait is 1 ms. This is a conservative
controller scheduling choice, not a measured pad delay bound. It makes the
required low-clock changes explicit; actual voltage, propagation, power-up,
clock ownership and future shuttle behavior still require inspection and
measurement. Enable/selection stays fixed throughout reset pulses and use.
Changing project or enable requires quiescing the current use and repeating
the startup contract. A captured stopped-clock reset remains pending until
clocks resume; enable-only changes do not acquire that behavior. Physical pulse
width, reset recovery/removal and propagation constraints still apply; these
call traces do not establish a metastability failure rate.

On an exception the helper attempts to assert reset, stop/take/park the clock,
and release RP bidirectional drive. It raises an error including cleanup
failures and does not claim cleanup succeeded if the device API is broken.

## Offline checks

```sh
python3 demo/asic-startup/test_startup.py --output build/asic-startup-checks-fresh
```

The fake board records API operations and counts reset-low rising edges. It
checks ownership, selected enable, parked release, idle readback, declaration
refusal and cleanup. A control explicitly labeled historical reproduces the
SDK's default clock-stopped reset pulse and observes zero raw-reset-low clock
edges in the old synchronous-baseline fake. That fake intentionally does not
model the qualified ASIC's asynchronous capture. These are controller call-trace
checks; they do not simulate RTL, RP2040 instructions, pad propagation or
metastability. Separate public-pin RTL and mapped-netlist checks cover the
qualified ASIC. No test opens hardware or imports the board SDK.

The first `build/asic-startup-checks-01` run passed ten checks using an incomplete
fake: it omitted selection's `safe_bidir()` side effect and per-pin dedicated
input modes. Independent review caught both omissions. That result is retained
but does not validate the corrected helper. The corrected fake releases UIO on
selection, models dedicated input modes, and tests restoration before any clock
pulse, including failed restoration, stuck-high input and failed mode-setting
controls. Its fresh run is `build/asic-startup-checks-02`. The original input
hashes and traces remain in checks01; its overwritten source files were not
saved as a separate snapshot.

For Buscraft, `prepare()` additionally requires `pin_mapping` (four physical
UIO indices) and `writable_mask` (four logical output permissions), validated
before pin I/O. Put the portable `routing_host.py` and `flex_host.py` beside the
startup adapter. The declaration records intended wiring; startup itself
restores both engines' default routes. Configure the stopped selected engine
through the loader afterward. Startup is a global reset, not a selective remap.
