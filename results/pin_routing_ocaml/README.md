# Retained OCaml checks on configurable routes

This checkout contains the [historical two-engine results](receipt.json) and
[archive hashes](manifest.json). Each `source_head` identifies an earlier
development commit. The recorded source snapshots identify the exact OCaml
4.14.2 client and checker used in each run.

| Engine | Logical P0/P1/P2/P3 mapped to UIO | Writable mask | Repaired image | Original short-read image |
| --- | --- | --- | --- | --- |
| 0 | 6 / 1 / 4 / 3 | 4 | 120/120, qualified | 96/120, rejected |
| 1 | 2 / 5 / 0 / 7 | 4 | 120/120, qualified | 96/120, rejected |

Each client invocation was compiled from its retained OCaml source, called the
Python qualification command, and executed the requested routing RTL. Both
engines also rejected address 128 before launching the checker, and rejected
reuse of an existing evidence directory without changing the completed receipt.
The mask allows only the event on logical P2 to drive a physical pin.

The private engineering repository `stephenebert/buscraft` at `39baefd6`
includes `engine0.tar.gz` and `engine1.tar.gz` in this directory.
Each archive includes the compiled client, compiler logs, command arguments,
exit codes, runtime identities, raw CSV, simulator outputs, source snapshots,
accepted and rejected firmware and independent recipe reports.
The hashes check consistency within the packet.

Run the offline checker from the root of that engineering revision.

```sh
python3 -B tools/check_routing_ocaml.py
```

The offline checker validates every retained file against the pinned manifest,
matches source snapshots to the archived release, checks process commands and exit
codes, and independently decodes all 480 histories again. It does not compile
OCaml, launch a simulator, rebuild dependencies or measure a physical board.
The original runs reused the recorded pinned local Docker image; they are not
fresh dependency-installation evidence. The compiler itself is identified by
version/path/hash in the receipt; its full toolchain is not included here.

To perform new executions with an installed OCaml compiler, follow
[the client instructions](../../demo/ocaml-trigger/README.md). The
[eight-chapter reviewer](../../docs/archive/reviews/routing-reviewer.md) is separate and reruns
both full eight-candidate recipe matrices from the final committed source.
