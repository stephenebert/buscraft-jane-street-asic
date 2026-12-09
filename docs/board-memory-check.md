# Checking the controller's board memory

**Actual board RAM remains unmeasured.** The completed 128 KiB run used the
64-bit Unix MicroPython port and an SDK-shaped transport. Its final 36,224
free bytes do not predict the heap left by the RP2350 firmware, the installed
Tiny Tapeout SDK, shuttle manifest and user configuration. Neither the nominal
chip SRAM nor a successful import establishes that the complete trial fits.

The reviewed target is the ETR revision 3.3 carrier and SDK commit
`d485c7a9986336024e35d790568fca33be1c5665`. An exact installed board firmware
binary has not been identified or executed. Tiny Tapeout distributes a UF2
containing the runtime, SDK and configuration; its normal startup creates the
board object and loads configuration. Those allocations must be present when
measuring the controller. See the [pinned SDK installation and startup
instructions](https://github.com/TinyTapeout/tt-micropython-firmware/blob/d485c7a9986336024e35d790568fca33be1c5665/README.md).

## The prepared probe

[`memory_check.py`](../demo/asic-bringup/memory_check.py) records MicroPython's
allocated/free heap before and after collection, controller imports, receipt
hash dependencies, runtime identity and an optional single contiguous
allocation. It does not import or instantiate the SDK, construct a controller,
select a project, drive a pin, or start/stop a clock. It keeps the SDK's existing
allocations alive. A module appearing in `sys.modules` is an observation, not
proof that the SDK has been initialized correctly.

Only call it when there is **no armed trial or time-critical activity**.
Collection, allocation and printing can pause the interpreter even though the
probe does not touch GPIO. Do not insert it into event monitoring or a running
JSON controller session. The explicit `quiescent=True` flag is the operator's
confirmation of this condition; it does not inspect hardware.

After the real board's normal startup and with the six controller files from
[the controller guide](../demo/asic-bringup/CONTINUOUS.md#prepare-before-connecting-the-linux-fixture)
plus `memory_check.py` on its import path, run this at the board REPL:

```python
import json
import memory_check

# Enter the inspected board/shuttle, installed SDK revision, and UF2 SHA-256.
# These are recorded declarations, not automatic verification of installed bytes.
report = memory_check.check(
    quiescent=True,
    board_identity=observed_board_and_shuttle_identity,
    sdk_revision=installed_sdk_revision,
    firmware_sha256=installed_uf2_sha256,
    reserve_bytes=2048,
)
print(json.dumps(report))
del report
```

Save the complete serial transcript, firmware file/hash, controller source
hashes, configuration and shuttle-manifest identity. The 2,048-byte allocation
is an optional fragmentation diagnostic chosen because an allocation of that
size failed in the old Unix workload. **It is not a required free-memory
threshold or a board acceptance criterion.** Zero disables the allocation;
the probe accepts explicit sizes up to 65,536 bytes. An allocation/import
failure is recorded as `status: failed`. `status: completed` means only that
this probe finished; `board_qualification` remains false.

## What closes the remaining check

With hardware available, run the documented controller workflow using the
actual SDK and configured images. This step selects, resets and programs the
chip, so it belongs to the existing bring-up procedure, not the import probe.
Capture a memory checkpoint after construction, routing and program loading,
**before ARM and before starting a peer**:

```python
print(json.dumps(memory_check.snapshot('configured_before_arm', quiescent=True)))
```

Do not collect or print checkpoints during the armed interval. Save the real
ARM/event/FINISH receipts and independent bus observations, then take a final
checkpoint after shutdown. Repeat cold starts and the intended maximum-size
program/peer configuration, including the invalid-image and transport-failure
paths. Keep all failures and identify exactly which configuration passed.
Endpoint free-memory counts are not peak measurements; successful execution
of the intended workload is the stronger test. A real board receipt would
qualify that firmware/configuration, not every future SDK or workload.

## What was checked locally

The probe itself has been tested under CPython with deliberate missing-counter,
import and allocation failures, and under the existing MicroPython v1.26.1
Unix executable with a 128 KiB heap. The runtime probe imports the actual
controller modules and receipt dependencies and requests a 2,048-byte block.
This validates the measurement helper; it does not substitute for an RP2350
board run. The helper is separate from the preserved 13-case qualification and
does not alter its source snapshots or memory figures.

Local probe evidence is in `build/board-memory-probe-20261017-02/`. No board was
connected, no firmware was flashed, and no hardware/SDK state was changed.

To test the helper again from the repository root, use the already-built
runtime from the [MicroPython instructions](../experiments/micropython_controller/README.md):

```sh
python3 -B -m unittest discover -s test -p test_board_memory_check.py
MICROPYPATH=demo/asic-bringup:demo/asic-startup /absolute/path/to/micropython \
  -X heapsize=128K -c 'import json,memory_check; r=memory_check.check(quiescent=True,reserve_bytes=2048); print(json.dumps(r)); assert r["status"] == "completed"'
```

If memory exhaustion prevents even a complete report, retain the traceback
and classify the probe as failed; missing fields are not passing observations.
