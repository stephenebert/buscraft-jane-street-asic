# Write-up figures

The architecture and short-read diagrams are original explanatory schematics,
not measured physical waveforms. Regenerate them with Python and Matplotlib:

```sh
python3 docs/figures/race-window/create_figures.py
```

The race-window figure must be generated from a completed, independently
qualified 30-case audit. It refuses missing or duplicated cases, uses actual
observed offsets, and reports prediction disagreements without filtering them:

```sh
python3 docs/figures/race-window/create_race_window_figure.py \
  build/race-window-audit-02.json \
  --output-prefix docs/figures/race-window/race-window-observed
```

The adjacent JSON records the audit SHA-256 and every plotted point. No line or
filled band interpolates the sampled outcomes. Dashed timing markers refer to
the old driver's first service only; repaired zero-flag paths skip later reads.
Matplotlib is a reporting dependency and is not needed to run the DUT matrix.
