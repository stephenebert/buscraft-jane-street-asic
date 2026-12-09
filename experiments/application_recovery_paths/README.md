# Recovery across application handoffs

This expands the retained Linux recovery test without changing the target firmware or RTL. The old case lost the approval process only before the third ACK, and its retry repeated the original payload. A successful return could therefore hide a stale payload.

The frozen plan tests loss before each of the three ACKs, plus a healthy case. The real Linux app keeps the same open I2C descriptor, receives the first result, requests explicit selected-engine rearm, then sends different data. A fifth boot deliberately reuses the old payload: ioctl success alone must not qualify it.

Each boot also sends a wrong response id, a truncated response and an oversized positive status into the real kernel fixture. The fixture must reject each before accepting the real wire result. An independent observer reconstructs the I2C bytes, ACK ownership and STOP from public pins; ties them to guest and bridge logs; and compares the concurrently running UART with a separately simulated isolated reference.

Predeclared expectations are in `plan.json`. All cases retain the 16 ms operation deadline, 34 ms stale approval and 36 ms explicit rearm. Positive cases require a fresh retry `40 01 a5`. Approval loss must produce Linux EIO and release the bus without resetting the peer engine.

The experiment reuses the source and independent decoders of `stalled_host_linux`. Guest code and the original kernel fixture are GPL-2.0-only; the Python fixture is Apache-2.0. Raw output, source snapshots, dependency hashes and unfavorable results belong under `build/`, with a small result record in `results/` after execution.

Limits: a generic ACK target, not a register-accurate device or storage model. This exercises actual Linux I2C core and i2c-dev through a virtual adapter, plus digital RTL. It does not measure a physical Linux controller, wall-clock service latency, analog electrical behavior, SDF delays or silicon. The unchanged two-engine hardware baseline and firmware are preserved.

## Run

Use the qualified dependency setup in [the Linux recovery guide](../../docs/archive/notes/stalled-host-linux-review.md), then pass the directory containing its `completion.json`:

```sh
python3 experiments/application_recovery_paths/reproduce.py \
  --dependency-build build/<qualified-linux-dependency-build> \
  --output build/application-recovery-01
```

The command checks the existing runtime, kernel and dependency receipts; rebuilds the small unchanged fixture module; freezes all measured sources; executes five Linux boots and five isolated UART references; and audits them. It uses only the local Docker socket, 2 CPUs and at most 3 GiB, with networking disabled. It does not launch hosted workflows. An existing output directory is refused so failed runs remain available.

A successful result means all four positive cases passed, the actual stale-payload guest was rejected for freshness while its remaining checks passed, and all 44 corruptions of copied positive-case observations were rejected. Those observer controls are separate from the actual guest boot. The full log and trace are retained under the output directory; `audit.json` records the outcomes.
