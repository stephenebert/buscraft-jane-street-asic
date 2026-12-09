# Pre-execution comparator correction

2026-10-30, after linux-01/02. The earlier changing-stream helper reloads before
every transfer, including a redundant first healthy load even though construction
already loads healthy. Preserve those observations, but they overstate required
host activity. The final comparison will reload only when the next reply differs
from the loaded raw word. For healthy/fault/recovery that means exactlytwo
between-read reloads, versuszero autonomous reloads after initial setup.

Rerun the same buffered-stream-only guest, same application source/binary, same
cached kernel/module, same candidateRTL, threecases including realLinux no-advance
negative control. Expected guest/application/kernel/module hashes must remain
identical to linux-02. Update independent comparator inventory to requiretwo
reloads and verify they occur only after reads1 and2. No other acceptance changes.
