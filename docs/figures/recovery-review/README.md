# Recovery figures

Two figures for the judges’ brief and Buscraft write-up. PNGs are 200 dpi at
6.5 inches wide (1300 pixels); SVGs retain editable text. Labels are at least
9 points at that width. They use the existing Buscraft figure style.

| Figure | Suggested caption |
| --- | --- |
| [Recovery sequence](recovery-sequence.png) | When the approval client disconnects, the target releases its final held ACK at +16.000050 ms. Linux receives `EIO`; a stale approval is ignored, and an explicit rearm permits a successful retry. The peer UART stays unchanged. |
| [Recovery configuration](recovery-integration.png) | Engine 0 runs the unchanged 11-word UART program while engine 1 runs a 50-word controlled ACK target. The existing watchdog enforces one 16 ms operation budget across progress. All eight planned RTL cases pass, including expiry, stale approval and successful retry. |

The sequence is a conceptual explanation of the recorded Linux/RTL run, not
a physical waveform or a linear time axis. The 16 ms budget is instrument
policy, not an I2C requirement. Power, clock and the independent bus controller
continue when the approval client disconnects. `EIO` is the virtual adapter's
mapping; another controller may report a different error or time out sooner.
The complete UART output/enable trace matches its isolated reference from
100 µs through 50 ms, with at least 779 complete frames.

The eight-case configuration result comes from a separate RTL experiment.
The programs exercise a bounded ACK target rather than a complete I2C device.
Neither figure adds a new experiment, SDF delays or physical measurements.

Regenerating the figures requires the original `results/stalled_host_linux_clean.json`,
which is absent from this checkout. With that file restored, run the following
from the repository root with Python and Matplotlib.

```sh
python3 docs/figures/recovery-review/create_figures.py
```

The generator checks the retained result values before drawing and rejects
text outside the canvas. [figure-notes.json](figure-notes.json) records full
SHA-256 hashes for the generator, both result files and all PNG/SVG outputs,
plus execution commits and longer captions.

The [Linux verification record](../../../results/stalled_host_linux_clean_verification.json)
summarizes the restored cases. The [RTL result](../../../results/stalled_host.json)
contains the Buscraft measurements.
