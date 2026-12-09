# Problem discovery

Research date: September 19, 2026.

This is a recommendation based on published engineering documentation and reported customer needs. No interviews or physical hardware experiments have been performed. A bounded software experiment now exercises actual Linux interrupt-handler code. Architecture and novelty remain open.

## Follow-up decision

The original I2C recovery case below is already covered by Linux's fault
injector and recovery fixes. It remains useful, but does not establish a new
capability. The follow-up examined six additional published failures or tool
limitations before selecting one small experiment.

| Case | Primary evidence | Strong practical alternative and decision |
| --- | --- | --- |
| AD7124 data transitions become false ready interrupts because one pin serves both functions. | [Failure report](https://lists.openwall.net/linux-kernel/2024/11/11/698), [Linux fix](https://github.com/torvalds/linux/commit/a87ef09b1fdf75fdc2d6b386ff23a35589173055) | One shared FPGA/PIO output preserves the interaction. Selected for a reproducible benchmark because an inaccurate emulator can hide the bug. |
| I2C-HID feature report during reset suppresses completion on a Lenovo Yoga 900 touchpad. | [Fix and trace](https://lists.ubuntu.com/archives/kernel-team/2016-February/071860.html) | Stateful MCU I2C target plus timer and IRQ is credible at the reported millisecond interval. No distinct hardware need. |
| Debugfs reads MCP23x17 interrupt-capture registers and consumes a pending interrupt. | [Upstream fix](https://lkml.indiana.edu/hypermail/linux/kernel/2010.3/05698.html) | Register side-effect model and event logging suffice. [Renode](https://renode.readthedocs.io/en/latest/advanced/writing-peripherals.html) already provides read-clear semantics. |
| ADXL380 FIFO receives channel entries individually, while the driver assumes complete groups. | [Author's patch](https://patchew.org/linux/20260106193627.3989930-1-flavra@baylibre.com/20260106193627.3989930-2-flavra@baylibre.com/) | A queue with a nonmultiple count exposes the overread. No timing accelerator is required. |
| NORbert's replacement flash data starts after the first SDRAM burst; a trap-fired log does not certify every delivered byte. | [NORbert documentation](https://github.com/ArthurHeymans/NORbert#toctou-traps) | Improve the existing FPGA prefetch path and independently capture MISO. This is a specific gateware limitation, not an open category-wide gap. |
| ECU failures leave persistent diagnostic state that changes subsequent fuzz cases. | [EcuFuzz, sections 3.5 and 4.3](https://chenbihuan.github.io/paper/issta25-chen-ecufuzz.pdf) | The authors already use diagnostic cleanup commands. External pin hardware alone cannot guarantee rollback of hidden DUT state. |

The [shared-pin experiment](shared-pin-irq-experiment.md) runs the exact
isolated Linux handlers before and after the GPIO fix. All 9,324 bounded
cases agree with an independent summary predicate. It demonstrates a false
pass caused by removing a real pin interaction from the model. This is not
a physical reproduction or an established new verification method.

**Decision:** keep the shared-pin bug as the first concrete fidelity benchmark.
None of these six cases currently supports a new dedicated hardware feature.
Existing PIO/FPGA realizability does not itself disqualify a competition idea;
we still need a specific contribution and a measured benefit over a competent
implementation. Do not turn this shortlist into six new chip features.

The subsequent [automatic-regression experiment](generated-driver-regressions.md)
does generate the ADC and MCP23x17 scenarios through one shared search. It also
finds close prior art and shows that ordinary random testing readily discovers
both supplied models' failures. This establishes reusable regressions, not a
novel test-generation method or a physical test compiler.

## Original problem framing

Firmware engineers need to reproduce a peripheral communication failure on a real board, then rerun it to verify that a fix restores correct operation.

The first user is an engineer maintaining a board's device drivers or boot firmware. The first case is I2C bus recovery after an interrupted transaction. Their desired outcome is a repeatable regression test with a clear failure condition and an independently measured trace.

## Evidence and alternatives

| Problem | Published evidence | Assessment |
| --- | --- | --- |
| Reproduce a bus fault at a chosen protocol event. | Linux provides tests for stuck lines, incomplete transfers, and lost arbitration. Its interrupt-based arbitration trigger can miss early bits. An interrupted write followed by careless recovery clocks can alter device registers. [Linux documentation](https://kernel.org/doc/html/latest/i2c/gpio-fault-injection.html) | Best starting point: specific failure mechanisms and observable recovery behavior. |
| Substitute a sensor without changing the controller's normal polling behavior. | A thermal-control customer needed a new emulated temperature reading on every poll. The documented Aardvark solution adds a handshake while the host updates each response. [Customer case and vendor solution](https://www.totalphase.com/blog/2016/06/can-best-use-aardvark-i2cspi-host-adapter-i2c-slave-realistically-emulate-sensor-readings/) | Strong alternative. A bounded device model is plausible; arbitrary sensor emulation would expand scope. |
| Turn a captured failure into repeatable input. | Saleae documents exporting captures to a separate pattern generator, including format conversion and sample-rate matching. [Replay workflow](https://www.saleae.com/support/specifications-hardware/usb-and-connectivity/using-saleae-logic-devices-with-third-party-pattern-generators) | Useful supporting workflow. Flat playback cannot adapt to a board's changing responses. |

These rankings are engineering judgments. The sources establish concrete use cases, not market size or a preference for our future chip.

## First user story

An engineer changes an I2C recovery routine. Ordinary reads pass. They need to check what happens when a peripheral is left midway through a write.

The proposed test fixture would reproduce that state, observe recovery, and check both bus availability and the peripheral's register contents. A driver that resumes communication while changing the wrong register should fail the test.

The test should run again after every firmware change. The engineer should be able to vary the interruption point and share the scenario with another developer. These are proposed requirements, not implemented capabilities.

## What a useful demonstration would show

1. An explicit fault scenario exposes a known defect in a test driver. A deliberately flawed driver is acceptable for the initial demonstration and must be labeled as such.
2. The corrected driver passes the same scenario and a defined sweep of nearby timing conditions.
3. Independent measurements confirm the injected event and its timing bounds.
4. The result checks recovery time, returned data, and unintended register changes.
5. A saved scenario and one host command reproduce the test.

The eventual programmable engine should also support ordinary UART and SPI firmware. The fault-testing use case must preserve the competition's general-purpose requirement.

## Existing solutions we must take seriously

- Linux already offers an open-source I2C fault injector. Its documented timing limitation is specific to its interrupt-based trigger.
- [Raspberry Pi PIO](https://www.raspberrypi.com/documentation/pico-sdk/hardware.html#hardware_pio) already provides programmable, deterministic pin control. Hardware timing alone does not establish an advantage.
- [Glasgow](https://glasgow-embedded.org/en/intro.html) provides adaptable FPGA interfaces. [Bus Pirate](https://docs.buspirate.com/docs/logic-analyzer/logic-command/) combines protocol activity with logic capture.
- [Corelis](https://www.corelis.com/education/tutorials/i2c-tutorial/) supports sequential protocol triggers. [Acute PX2816B](https://acutena.com/en/products/protocol-exerciser/px2816b-protocol-exerciser/) advertises error injection and automation APIs; its current page lists SPI support as still in development.
- [Digilent WaveForms](https://files.digilent.com/manuals/WaveForms/3.25.1/patterns.html) already supports custom pattern generation, triggering, and repeat operation.

We have not established a cost, performance, usability, or originality advantage over these tools.

## Boundaries and remaining questions

Start with digital behavior on an isolated test board. A small protocol ASIC does not reproduce analog noise, voltage droop, or every electrical failure. Pullups, voltage compatibility, and open-drain output behavior belong in the bench design. Timing resolution, memory capacity, and physical fit still need measurement.

For SPI or UART, device substitution should be considered separately from altering an existing device's driven signals; a transparent intermediary would require additional interfaces and timing analysis.

Before choosing an architecture, determine which failure sequences current PIO or FPGA fixtures make cumbersome, what timing bounds matter, and what evidence makes a recovery result trustworthy. The next research step should compare solutions to this specific user story.
