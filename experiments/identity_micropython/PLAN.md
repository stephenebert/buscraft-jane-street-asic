# Portable diagnostic API MicroPython check

Declared before execution on 2026-10-30. Reuse the cached MicroPython Unix v1.26.1
binary with SHA-256 `289fea435e23c025598b4983ea19d2962a0cdab916d853b8ddeb1cf0c03dd9d8`
and cached runtime image `sha256:98961383f16613376b697650e444095510b8b00dfe95179e8ab6a314991ebe8b`.
No network access, dependency installation or rebuild is authorized/needed here.

Run unchanged `diagnostic_host.py`, `routing_host.py` and `flex_host.py` with a
128 KiB VM heap. A bounded in-process protocol double supplies public Link
callbacks and two 128-word validity-tracked memories. Exercise both engines,
complete identities, 1/53/128-word replacement and all-slot verification, valid
zero versus invalid memory, bounded generators and invalid inputs, running and
paused rejection, wrong identity, corrupt word/validity, mid-read expiration,
peer memory preservation, and no automatic START. Compare workload results to
CPython. Keep operation counts, source/runtime hashes, logs, and any failures.

This establishes syntax/runtime compatibility and completion of this workload
within the configured Unix VM heap only. Callback-time free-heap samples and
post-GC checkpoints are not peak live-memory measurements. The double is not RTL,
the RP2350 MicroPython port, SDK/board firmware, physical transport or latency
measurement. The separately source-bound RTL tests establish loader behavior.
