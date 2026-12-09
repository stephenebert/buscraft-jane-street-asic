# Legacy single-engine RTL mutation checks

This experiment targets **legacy-v1**, the retired single-engine design in
`src/project.v` and `src/programmable_output.v`. It does not measure Buscraft
test sensitivity. The current design has separate, source-bound
[formal ownership and watchdog controls](formal-safety-review.md), including
six detected RTL mutations and the separately reported follow-up controls.

The existing pin-level tests detected all eight declared RTL faults in the
[executed record](../../../results/rtl_mutations.json). The unchanged design passed
all eight selected test groups. An equivalent XOR-zero input assignment also
passed. The experiment left the production RTL and tests unchanged.

The [catalog](../../../test/rtl_mutations.json) declares each exact source replacement
and its selected test before execution. Each variant changes one source site
in an isolated copy. Tests observe top-level pins, loader status and digital
protocol peers. Some instruction tests additionally compare those outputs with
the independent executable ISA contract.

| Injected fault | Observed detection |
| --- | --- |
| Watchdog stops counting during PAUSE | Driven enables remain active when the reference expects expiry |
| Input synchronization loses one stage | An output changes one clock earlier than the contract |
| Open-drain SHIFT omits inversion | I2C write faults instead of reaching its successful pause |
| SET cannot release an output enable | SWD peer detects continued drive during turnaround |
| UART receive shifts in the wrong direction | Received `69` differs from expected `96` |
| PAUSE releases the bus | SCL hold enable is missing at the breakpoint |
| SPI reverse-copy becomes an ordinary copy | Dependent reply is `69` instead of `96` |
| Reset waits for a clock before releasing pins | Output enables remain `F0` when immediate release requires zero |

The values in the table are hexadecimal. The synchronization case checks
digital latency; it does not model metastability.

## Reproduce

Use Python with `test/requirements.txt`, a native make and Icarus Verilog:

```sh
source .venv/bin/activate
python tools/check_mutations.py
```

The runner also supports the repository's bundled Icarus installation. Copies,
compiled simulations, XML results and logs stay under `build/rtl-mutations`.
The default summary is `results/rtl_mutations.json`; `--output` selects another
path. Sources and exact replacements are hashed in the summary.

A detection requires the selected test to appear in the XML, report an
`AssertionError` exception type, and return a failed simulation status. Every
failed selected test must be an assertion failure. Compile failures, absent or skipped
selected tests, unexpected executed tests, timeouts and other infrastructure
errors are inconclusive. Filtered-out tests may appear as skipped in cocotb's
XML. They are not counted as executed tests. The baseline and equivalent
control must pass, and production source hashes must remain stable throughout.

The dedicated GitHub workflow selects legacy-v1 explicitly. When enabled, it
repeats this experiment and saves logs, source variants and XML results as
private artifacts. Actions remain disabled during private preparation.

## Interpretation

These are eight hand-selected behavioral faults, not a random sample of all
possible defects. An 8/8 detection result demonstrates sensitivity to these
specific mistakes. It is not a statistical coverage estimate, proof of protocol
compliance, verification of analog pad behavior or evidence of physical MCU
operation. The equivalent control also demonstrates that a source change alone
does not cause the runner to report a detected fault.
