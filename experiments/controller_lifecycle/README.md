# Interrupted upload checks

This experiment probes failures partway through a program upload. It runs the
actual continuous controller, inherited loader operations and shared transport
framing against a small two-engine callback stub.

From the repository root, with Python 3 and its standard library:

```sh
python3 -m experiments.controller_lifecycle.probe --output build/controller-lifecycle-review/result.json
python3 -m unittest discover -s test -p 'test_controller_lifecycle.py'
```

Choose a new output filename for each run. Existing receipts are never
overwritten. The [retained result](../../results/controller_lifecycle_20261028.json)
includes exact hashes of the probe and reviewed controller sources. These
hashes identify the execution more precisely than the accompanying commit when
files have uncommitted changes.

A three-word upload has nine command commits and 216 callback positions. We
inject `OSError`, `MemoryError` and `KeyboardInterrupt` at each position,
including before and after each write, for **648 failure cases**. A write may
have changed the stub's memory before its callback raises. Every case must:

- Reject successful completion and invalidate the incomplete transport session.
- Discard the previous image receipt and reject ARM without further transport I/O.
- Release the Pico output-enable mask without changing global reset or clock.
- Preserve the modeled peer's running state and image.

Nine further cases reject each command with a completed acknowledgement. These
must keep framing usable, discard the image receipt, refuse ARM, and permit a
fresh STOP/CLEAR/address/load sequence with the expected final program hash.

All **657 cases passed** in the retained execution. No new controller defect was
reproduced. The original local probe and its receipt remain separate evidence
under `build/controller-blindspots-20261028-01/` when that capture is available.

This is a CPython test of failure handling. Ownership and route readback are
stubbed; the peer is modeled state, not concurrent RTL. `MemoryError` is raised
deliberately rather than produced by exhausting a MicroPython heap. The probe
does not qualify the board SDK, USB, clock timing, wiring or silicon, and it
does not establish that other bugs are absent.
