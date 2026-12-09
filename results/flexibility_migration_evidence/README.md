# Two-engine migration evidence

[The migration summary](../flexibility_migration.json) binds four independent
sets of receipts to the unchanged `flex-v2` RTL. The [migration guide](../../docs/flex-migration.md)
documents wiring, profile selection and reproduction commands.

| Component | Retained result | Stored evidence |
| --- | --- | --- |
| Board adapters | Manual and continuous operation on both candidate engines, plus legacy regression; six restored audits pass | Public-pin and SDK-shaped transcripts, executed sources, audit and corruption-control results |
| Linux | 18 candidate kernel boots across both banks; 30 race-window boots on engine 0 match the predictions | Compact execution receipts, source identities, event observations and controls; full raw run directories remain local |
| Timing | 288 analyzed cases, 256 RTL timing replays, extended-address ISA checks | Compressed raw reports, traces, model controls and failed development runs |
| Reviewer | Six chapters from a clean committed checkout; 1,920 recipe histories | Complete compressed result directory, source snapshots, logs and recorded waveform pages |
| OCaml | Repaired firmware passes 120/120 histories for each of two candidate banks and the legacy profile | Three complete execution packets; old firmware passes only 96/120 and is rejected |

Run from the repository root:

```sh
python3 tools/check_flex_migration_evidence.py
```

This verifies each stored file, decompressed receipt and archive member against
its recorded SHA-256 and size. It does not repeat the simulations or prove the
functional assertions by itself. Each component retains its separate auditor
and the source identities that were actually executed.

To view the stored reviewer result without rerunning it, extract
`reviewer/reviewer-result.tar.gz` into an empty directory and open its
`index.html`. The archive includes the complete result tree. The OCaml and
board archives have separate inventories in their manifests. Original local
paths in receipts identify provenance; they are not portable reproduction
commands.

The reviewer used clean committed source with cached, pinned Docker layers.
The Linux runs reused the retained kernel and driver modules. No fresh
dependency installation, physical board or manufactured silicon is claimed.
The earlier physical checks remain bound to identical candidate RTL; they were
not rerun here. Failed controls and development findings are retained rather
than counted as successful functional cases. The original single-engine
release and submission metadata remain separate.
