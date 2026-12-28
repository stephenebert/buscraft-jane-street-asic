# Captured high, read low, no rising event

Suggested write-up label: **Figure 3b**. This supplemental figure leaves existing
figure numbers unchanged.

![Measured short-pulse timing](short-pulse-observed.png)

**Caption.** A 1200 µs input pulse is captured by the modeled MCP23017, but the
historical Linux driver with both earlier repairs reads GPIOA after the input
has fallen and delivers no rising notification. The first INTCAPA read returns
high; its clear allows the later falling edge to capture low again. UART bytes
continue on the other Buscraft engine. Every displayed interval uses the same
linear simulation-time axis. The complete 12.3953 ms UART trace, including
193 complete frames, matches isolated execution. This is an RTL/digital-model
result, not a physical pulse-width limit or a diagnosis of current Linux.

The figure shows the first 1.85 ms after the initial INTFA read-address ACK for
`complete_fix-delay_0010us_pulse_1200us`, one of the retained 20 cases. It does
not depict the full Linux boot or the full observation interval. Application
notification count is a separate end-of-run outcome, not a timed waveform.
Input and IRQ are actual public-pin traces. Read rectangles span the audited
whole-byte snapshot to clear instants; these are explicit peripheral-model
assumptions, not a claimed hardware sampling aperture. The wire recorder's
snapshot markers follow the model's read records by 2 ps, retained in the JSON.

UART rectangles are independently decoded 8N1 frame intervals, not a voltage
waveform or estimated activity band. Boxes at the window boundaries are clipped
and left unlabeled. A dot means space; `r` and `n` mean CR and LF. The plot does
not claim Linux CPU/IPC waiting advances RTL time; bus and query operations do.

## Recreate

From the repository root, with Python 3 and Matplotlib:

```sh
python3 docs/figures/short-pulse/create_figure.py
```

The script reads the tracked report and source/observation archive in memory,
checks the archive and each selected file against the recorded SHA-256 hashes, and
matches the raw observation and console identities to the qualified case.
It never extracts paths, imports experiment code, changes frozen evidence or
runs the simulator. It independently decodes the UART pin values, compares its
decoded bytes against the audit, and compares the full output/enable trace
against the isolated reference after aligning only the public START origins.

Outputs are the SVG, 1560 × 1260 PNG, and `short-pulse-observed.json`. The JSON
retains exact integer-picosecond plotted observations, source hashes, pinned
driver identity, outcome, plot choices, and renderer versions. The SVG is
6.5 × 5.25 inches, matching the write-up's 468 pt content width; text remains
text and can be edited in a vector editor. No gaps are removed or rescaled.

Primary evidence:

- `results/short_pulse_linux.json`
- `results/short_pulse_linux_evidence.tar.gz`, SHA-256
  `955e58e957983aa24d11c3c982a8d2baacc35a50c4f83ff6061edc43081d7456`
- Archive member
  `matrix/complete_fix-delay_0010us_pulse_1200us/wire/observations.json`, SHA-256
  `b148ff48b6430befe7203d68d08db19fa5315f149500de8fdc74e10545f91e61`

The report includes the original audit failure and the documented observer
corrections. This figure uses the qualified audit and unchanged original
observations; it supplies no additional DUT execution or new empirical result.
