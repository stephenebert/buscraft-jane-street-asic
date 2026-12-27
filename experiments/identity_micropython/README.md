# Portable diagnostics in MicroPython

The unchanged `diagnostic_host.py`, `routing_host.py` and `flex_host.py` passed
31 runtime cases under the cached MicroPython Unix v1.26.1 VM with a 128 KiB
heap. The bounded two-engine protocol double implements the actual Link's pin
callbacks, so framing, host identity validation, complete memory verification,
input bounds and rejection paths execute in the VM. CPython produced identical
workload counts: 25,359 frames, 4,631 commands and zero START commands.

The first source-bound attempt is retained in `build/identity-micropython-01/`.
Its report and logs are also retained in [evidence/run-01](evidence/run-01).
No runtime rebuild, dependency installation or network access occurred. The VM
binary SHA-256 matches the existing qualified runtime receipt:
`289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8`.

After explicit GC, the run recorded 106,272 bytes free after import and 101,696
bytes free after the workload. The lowest callback-time free-heap sample was
32 bytes before automatic collection; that includes collectible allocations
and is not a peak live-memory or board headroom measurement. The complete run
succeeded without reducing the 128 KiB heap workload.

```sh
python3 experiments/identity_micropython/run.py \
  --runtime /absolute/path/to/pinned/linux/micropython \
  --output build/identity-micropython-new
```

The runner requires an explicit `--runtime` copy of the same verified Linux
binary and the pinned cached image. It finds `docker` on `PATH`; `--docker`
selects an explicit executable. Every run requires
a fresh output directory and executes source snapshots, with failures retained.

This result establishes syntax/runtime compatibility and workload completion
within the configured Unix VM heap. It does not execute RTL, the RP2350 port,
Tiny Tapeout SDK, board transport or physical latency. RTL and peer UART behavior
are tested separately by [identity_readback](../identity_readback/README.md).
The CPython typed upload helper is outside this portable MicroPython API check.
