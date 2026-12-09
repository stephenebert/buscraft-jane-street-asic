# Flexibility candidate: compact evidence

These are byte-for-byte copies of the local experiment receipts. The
[manifest](manifest.json) records each original path, copy path, size and SHA-256.
The [summary](../flexibility_prototype.json) explains the outcomes and limits;
the [candidate README](../../experiments/flexibility/README.md) documents the
architecture and reproduction commands.

Both unsuccessful physical layouts are retained: run 03 failed the clock
fanout limit, and run 04 failed one fast-corner hold check. Run 05 uses the
repaired implementation strategy. The RTL and acceptance limits did not change.

Run 05 passes the full flow, the unchanged physical-metrics checker and all
nine official Tiny Tapeout prechecks. The final netlist matches the functional
replay. See the [physical check log](flexibility-physical-05/qualification/physical-check.log),
[precheck log](flexibility-precheck-04/precheck.log) and
[named check results](flexibility-precheck-04/tools/precheck/reports/official-checks.xml).
These are local results under the pinned native ARM64 tool environment.

The mapped run and early RTL mutation controls precede the runner's
source-snapshot binding repair. Their original runner is included under
`flexibility-mapped-01/sources/06-run.py`. Those receipts describe that historical
runner. The later RTL and routed checks use the corrected runner; the manifest
and original source hashes retain the distinction.

The copied final metrics can be checked directly from a checkout:

```sh
python3 tools/check_physical_reports.py results/flexibility_evidence/flexibility-physical-05/flow/candidate
```

This package supports inspection. It omits GDS, netlists, large logs, simulator
binaries and PDK/tool installations. Absolute paths in the original receipts
describe the execution environment; they are preserved rather than rewritten.
Clean source-export tests used existing local tools, not a fresh dependency
installation. The evidence does not establish board or manufactured-silicon
operation.
