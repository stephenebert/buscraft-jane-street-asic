# MAX31855 reply firmware

A firmware-only feasibility experiment for Buscraft. The [plan](plan.md)
defines acceptance before execution. Production hardware stays at the frozen
engineering baseline. This is a repeated, supplied digital result, not an
analog sensor or complete conversion model.

From the repository root, using Python 3 and Icarus Verilog:

```sh
python3 experiments/max31855/run.py --output build/max31855-local \
  --iverilog /absolute/path/to/iverilog --vvp /absolute/path/to/vvp
```

Choose a new output directory for each attempt. `--quick` is a development
subset, never the complete qualification. `--replay-source` runs from the
retained source snapshot; it still requires installed simulator executables.
The runner retains failed observations and rejects changed source files.

The contract uses a continuous 20 MHz core clock, SPI mode 0 at 156.25 kHz,
3.2 us clock phases and framing gaps, and an 800 ns deselection-release bound.
The selected-frame watchdog expires 819.2 us after arming. Three logical pins
are used (SO, SCK, CS); only SO is driven. Configure an exclusive bus or allow
the documented release interval before another device drives the data wire.
These are slowed digital conditions, not the manufacturer's 40 ns SO disable
specification, 5 MHz rating, or a drop-in electrical compatibility claim.

Each firmware image repeatedly supplies one constant 32-bit word. Eight
profiles exercise documented temperature/fault fields; two complementary raw
patterns separately exercise transport, including reserved bits. Raw transport
patterns are not valid sensor measurements. Temperatures in fault-marked
profiles are supplied payload bits, not valid temperature readings.

UART sends `BC` continuously on the peer engine. Isolated references use the
same loading/start schedule and stimulus. The independent auditor checks pin
ownership, framing, exact bits, drive setup/hold, release and watchdog timing,
public status, UART decoding and full UART output/enable trace equality.

This gate does not run Linux or an application. It does not model conversion
time, hot-plugging, analog temperature accuracy, pads, propagation delays,
metastability or manufactured silicon. No routed replay or SDF annotation is
claimed. A later software experiment must independently establish its API
behavior; these results alone do not establish a driver defect or originality.
