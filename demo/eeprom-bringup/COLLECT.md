# Explicit USB collection

`collect.py` acquires one requested case from three explicitly named macOS
`/dev/cu.*` USB serial ports, or one host-clock probe export from a single
explicit port. It does not discover devices, flash firmware, reconnect ports,
reset devices, or rerun a failed trial. The commands below perform live I/O only
when the operator supplies real device paths and executes them. None of this
collector's preparation tests opened a USB device.

## Prepare one trial

Use the reviewed bringup wiring and corresponding firmware artifacts. The host
must use `host_bringup_main.c`, whose banner identifies `profile=bringup-v1` and
whose log ends with an event count. The older preparation host has no terminal
count and is intentionally refused. Use the new eight-channel measurement
recorder, not the older two-channel `eeprom-capture-v1` recorder. The controller
remains the RP2040 smoke controller; it is not the historical Zephyr driver.

Reset the named devices before launching the collector, wait for their USB
ports to appear, and close other serial terminals. Fresh bringup firmware waits
for a literal `?` query before printing its preparation banner. That query does
not arm the device or change its GPIO/reset state. An already-run device
cannot be reused: reset it and choose a new output directory for a new attempt.
A reset/disconnect while the collector is open fails that acquisition; there is
no implicit reconnect or retry.

Replace all three example paths with the operator's identified, distinct ports:

```sh
.venv/bin/python demo/eeprom-bringup/collect.py \
  --case paired_busy \
  --host-port /dev/cu.YOUR_HOST \
  --controller-port /dev/cu.YOUR_CONTROLLER \
  --recorder-port /dev/cu.YOUR_RECORDER \
  --output build/my-physical-trial-01
```

The live CLI requires `pyserial` from `requirements-serial.txt` in the selected
Python environment. Importing the collector does not import it. The explicit
live CLI and the separately labeled local OS pseudo-terminal test do. The
serial adapter uses nonblocking reads, a one-second write timeout and
exclusive opens. Pyserial 3.5 asserts DTR before purging its input buffer during
`open()`. A banner printed on connection could be lost in that interval. The
collector therefore finishes opening **all** ports, then sends exactly one `?`
per role and reads the fresh replies. It performs no purge after opening, and
does not claim to preserve bytes emitted before the session.

The case is loaded from adjacent `cases.json`, or `--case-manifest PATH`.
Available IDs and their policy/mask/delay/retry/stall expectations come from
that file. Its exact bytes are SHA-256 bound into the acquisition report.
Optional `--artifact-manifest PATH` and `--flash-receipt PATH` attach JSON
metadata, their hashes and contents (each capped at 1 MiB). These are expected
artifact identities and operator records, not cryptographic proof of the image
running on a Pico. `flashed_image_identity_verified` remains false.

## Arming and terminal records

After all ports are fully open, the collector sends one nonarming `?` query per
role, including the single-port probe mode. Queries are recorded separately
from arm writes. A query failure or short write prevents every `a`; queries
are never retried or sent after arming.

The collector reads and validates all three preparation replies before sending
an arm command. Policy, mask, decision delay, injected stall, retry, configured
sample clocks and the fixed controller fixture parameters must agree. It then:

1. Sends one literal `a` to the recorder and waits for
   `ARMED eeprom-measurement-v1`.
2. Sends one `a` to the controller and waits for its matching `READY` line.
3. Sends one `a` to the host, which starts the already-armed fixture locally.

Each write is recorded before it is attempted. An exception or short write is
a failure and is never retried; its delivery state may be uncertain. An error
on a preceding role prevents the next arm. Available queued diagnostics are
drained in bounded rounds before advancing the sequence. The collector cannot
predict errors that a device has not emitted yet.

The recorder export consists of a JSON header, exactly `bytes` binary payload
bytes, and `END eeprom-measurement-v1` framing. Payload newlines, braces and
END-looking strings are data. LF and CRLF textual framing are accepted without
changing any stored byte. The host must supply its JSON, all event lines, and
`END eeprom-host-v1 events=N` with exactly N received events. The controller
supplies one JSON result. Extra bytes after any terminal record are rejected.

After all terminal records, a 0.5-second quiet guard checks for extra bytes,
bounded by a two-second drain deadline. Silence never completes a missing
header, payload, host END or result. The injectable transport contract also
supports an explicit clean EOF (`None`) after terminal records; pyserial never
uses that convention. Its empty read means only "nothing available now". A
serial exception/disconnect remains a failed acquisition.

## Bounds and evidence

Defaults are 45 seconds for preparation banners, five seconds for each arm
acknowledgement, 35 seconds for the trial/export, and 100 seconds overall.
Every line is capped at 8,192 bytes. Host/controller streams are capped at
65,536 bytes each. Measurement streams add the fixed payload size (160,000
bytes for `recorder8`, 4,000 for `host-probe`), header and trailer allowances to
that preamble cap. The first byte exposing a stream-cap violation is also
preserved. Unread bytes after failure are not claimed as collected.

The output directory must be fresh. It contains the role `.raw` files, a
`report.json` with file hashes, preparation metadata, query/arm write attempts, complete
host/controller results and event records, and `measurement.json` when the
independent decoder is reached. Each received chunk is saved and flushed
before it is parsed. Errors and keyboard interrupts preserve the bytes already
received and write a rejected report. Ordinary I/O failures are caught; power
loss or forced process termination cannot guarantee a final report.

`status=collected` and `acquisition_ok=true` mean only that the required
transport and declared metadata checks completed. Decoder acceptance verifies
framing, profile, completeness, loss flags and CRC. A perfectly transferred
idle waveform can pass those checks. It cannot pass the separate physical case
evaluation merely because the collector succeeded. The collector always sets
`physical_acceptance_verified=false`; the independent evaluator must compare
the wire trace, controller results, complete host event log and calibration.
Expected stale-choice and stopped-host error records remain collectible when
their declared errors match the requested case. Unexpected host/model errors,
capture loss, event overflow and controller trigger/budget failures are
rejected, with their raw records retained.

## Separate host-clock probe

Use the dedicated `host-probe` firmware and its reviewed wiring. This mode
cannot be combined with trial ports or `--case`:

```sh
.venv/bin/python demo/eeprom-bringup/collect.py \
  --probe-port /dev/cu.YOUR_PROBE \
  --output build/my-host-clock-probe-01
```

After fully opening its port, the collector sends `?` and validates the
preparation reply, then sends one `a` and receives the
`host-probe` measurement export. The firmware controls the local reset and
finite capture; USB does not clock or time the samples. A captured frequency
ratio is relative to the Pico's configured sampling clock, not independent
absolute clock calibration.

## Offline tests and reusable core

```sh
.venv/bin/python demo/eeprom-bringup/test_collect.py \
  --output build/eeprom-bringup-collector-tests-02
```

The suite uses deterministic fake transports and a virtual clock. One adapter
test uses three newly allocated local OS pseudo-terminals with real pyserial;
it opens only the slave paths returned by its own `pty.openpty()` calls. Peer
threads wait for `?` before emitting their banners, then wait for `a`, join with
a timeout, and close all owned
file descriptors. This tests the Mac serial adapter on CPU, not USB or hardware.
The suite exercises
fragmented/binary exports, all declared case metadata, independent decoder
integration, CRC/loss rejection, missing END/count mismatch, truncated input,
timeouts, duplicate/alias ports, wrong roles/policies, disconnects, short writes,
extra bytes, caps and existing-output refusal. Synthetic waveforms are explicitly
test data and provide no physical result. `--output` preserves the raw test
acquisitions and a source-bound `tests.json` in a fresh directory; omitting it
uses temporary directories. Unsupported non-POSIX platforms skip only the PTY
test with a reason. Missing pyserial is a failure, not a silent skipped test.

`collect(output, ports, case, opener, ...)` accepts injected `monotonic`, `sleep`
and `decoder` functions. `opener(role, port)` returns a transport with bounded
`read(n)`, `write(data)` and `close()` methods. Reads return at most n bytes;
`b''` means no data and `None` means explicit EOF. Reads must be nonblocking and
writes bounded. The collector checks this data contract and performs at most
32 reads per role per scheduling round. It cannot impose a deadline on an
arbitrary injected function that violates its nonblocking contract.
