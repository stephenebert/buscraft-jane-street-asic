# Delayed bus edges on Buscraft

![Recorded digital edges](delayed-edges.png)

This is one recorded routed-cell case from the board-delay experiment:
engine 0, nominal 4.7 kΩ / 100 pF loading, phase zero, a short read followed by
a complete target read. The 30 µs view is centered on the chip's actual event
output. Shading marks the selected bit window in the MCP receiver's SCL view.

The event's projected GPIO recognition has 5.881436 µs remaining before the
next selected SCL rising edge. This projection uses the declared 50 ns output
delay and 450 ns GPIO-recognition bound. The UART output/enable edges match
the isolated reference over the entire observation, containing 17 complete
frames. The figure zoom does not show the earlier short read; the auditor
checks that it produced no event.

The step traces are digital signals from the simulator. They are not measured
voltages or a SPICE result. Chip thresholds, propagation and GPIO recognition
are modeled assumptions. The cell models are functional, without SDF.
This single figure does not report the outcome of the full experiment matrix.

`figure-data.json` records the raw trace identities, observed timing and plotted
samples. Recreate with Python and Matplotlib, pointing at the original run or
the `retained/run` directory from evidence restoration:

```sh
python3 -B docs/figures/board-delay/create_figure.py \
  --run build/flex-board-envelope-01
```

The generator re-audits the selected case and UART reference before plotting.
It does not execute the chip simulator. PNG and SVG contain the same data.
