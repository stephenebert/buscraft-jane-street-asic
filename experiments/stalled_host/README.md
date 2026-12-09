# Stalled host recovery, with UART continuing

This is a bounded RTL comparison of the unchanged Buscraft and pinned Tempo
chips. New firmware acknowledges a generated three-byte I2C write after host
approval. A fixed overall operation budget must survive lost or partial host
messages, release the bus, reject stale approvals, and permit explicit rearm
and retry while the other engine keeps sending UART.

Read the [predeclared contract](../../docs/archive/plans/stalled-host-plan.md) and
[result review](../../docs/archive/notes/stalled-host-review.md). The target is a controlled
ACK mechanism, not a full EEPROM personality or a new complete Linux fixture.
Power and the project clock continue when the control connection stops.

## Reproduce

Use Python 3.10+ and the local ARM64 runtime from the existing
[dependency procedure](../../docs/short-pulse-clean-dependencies.md). This
experiment uses the pinned runtime already present locally; it does not claim
a new dependency build. Docker networking is disabled for simulations.

Supply the unchanged Tempo `protocol_emulator` directory at revision
`65e0a742c1f91ac730c137afea5e154287267d67`; the runner checks the RTL, assembler
and license hashes against `experiments/robust_trigger/source-lock.json`.
The result archive also carries those pinned sources under `source/vendor`.

```sh
python3 -B -m experiments.stalled_host.run run \
  --phase measured \
  --tempo-root /path/to/tempo/protocol_emulator \
  --output build/stalled-host-new
python3 -B -m experiments.stalled_host.audit_run \
  build/stalled-host-new --controls \
  --output build/stalled-host-new/audit.json
```

The output directory must be new. Measured runs require all eight cases for
all three arms, plus one identical-duration isolated UART reference per arm:
27 executions. Source, firmware, contract and runtime identities are frozen
before running. Existing Buscraft RTL, the available baseline package, and
prior pulse/SPI evidence are checked before and after.

`audit.py` reads only public-port CSV observations and the declared contract.
It independently decodes I2C bytes/ACKs/STOP, UART timing, host handshakes,
partial approvals, stale commands and rearm. Fault cases remain in the report;
a comparison is not successful merely because the simulator exits normally.
Copied-evidence controls test the observer without editing original traces.

## Comparison support

- Flex uses its existing LIMIT instruction once, after the first held SCL.
  Its RESUME command approves one ACK.
- Tempo per-wait is a useful native reference, with a 16 ms blocking timeout.
- Tempo deadline integrates a timer into UART and polls a shared event.
  Public UO5 is wired to spare UIO0; low proves its four-byte TX FIFO is full,
  making four consecutive PULL instructions nonblocking. Each approval is
  `ac ac ac ac`; the byte values are irrelevant, packet completeness matters.
  The selected host page must remain on engine1 while that feedback is used.

Each implementation has the same waveform/task contract and its own isolated
UART reference. Firmware sizes and support costs describe these tested ports;
they are not lower bounds on possible Tempo implementations.

## Restore the retained evidence

```sh
python3 -B -m experiments.stalled_host.evidence restore \
  --archive results/stalled_host_evidence.tar.gz \
  --index results/stalled_host_evidence_index.json \
  --destination build/stalled-host-restored
python3 -B build/stalled-host-restored/stalled-host-measured-01/source/experiments/stalled_host/audit_run.py \
  build/stalled-host-restored/stalled-host-measured-01 \
  --output build/stalled-host-restored/re-audit.json
PYTHONPATH=build/stalled-host-restored/stalled-host-measured-01/source \
  python3 -B build/stalled-host-restored/stalled-host-measured-01/observer-supplement/audit_host.py \
  build/stalled-host-restored/stalled-host-measured-01 \
  --output build/stalled-host-restored/host-re-audit.json
```

The first observer was frozen with the measurement. A separately hashed
retrospective supplement accounts for every public host request from 100 us to
50 ms, checks the fixed rearm/retry timing and binds each real ACK to its corresponding
host approval. Its source and report are inside `observer-supplement`.
It changes no stimulus, program, RTL or recorded result and executes no DUT.

The initial fixture compilation failure and intermediate engineering run are
retained in separately indexed archives listed in
`results/stalled_host_history.json`. The earlier failure was in our fixture's
wire declaration order, before any DUT execution. The intermediate reference
missed the overall deadline after progress; its ordinary wait timeout was
working as programmed. Neither result is a claim of Tempo incapability.
