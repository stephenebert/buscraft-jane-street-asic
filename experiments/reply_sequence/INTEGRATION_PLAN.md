# Production sequence entry: pre-execution integration plan

2026-10-30. Main source integration is now explicitly authorized; frozen release
and qualified RTL semantics remain unchanged. Own tools/reply_sequence.py and
sequence experiment/docs. Controller adapters are owned by the parallel adapter
agent. No RTL, global release, commits, pushes or hosted jobs in this task.

Expected outcome: centralize the existing generator behind a reusable production
API and CLI. Preserve exact qualified84/86 images, expose explicit20/40MHz timing
with40MHz default for the new entry, and keep historical experiment API default
watchdog64 for old call sites. Generate plainhex or self-describingJSON suitable
for the adapters' bounded uint16 iterable input. Bound input before output.

Update experiment snapshots to include the production implementation so fresh
RTL/Linux runs genuinely execute the production generator. Make Linux dependency
location explicit (binaries/+utility/) instead of a developer-machine path, while
retaining exact kernel/module/application-source and firmware acceptance. Re-run
meaningful CLI/input checks, compare machine images to retained qualified images,
and execute the bounded real Linux three-case packet from the new main location.
New traces, failure attempts, source hashes and commands must be retained. Cached
kernel/module/runtime/dependency sources stay identified as cached; app/guest/RTL
builds and observed transactions are fresh. No manufactured-hardware claim.
