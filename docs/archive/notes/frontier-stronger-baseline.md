# A stronger indexed comparison

The [byte-population comparison](byte-population-comparison.md) now implements
this test with meaningful saved and working bytes, direct indexed storage and
an eight-context interner. At N=8 the frontier uses 115.9% more mapped area than
direct indexing; at N=64 it uses 34.6% more than interning. However, it uses
12.39–12.65% less estimated cell power than interning at N=64 while meeting the
same 20 MHz response contract. This is a real tradeoff in the mapped-cell model,
not an eliminated advantage or a selected main architecture. The earlier small
kernel sources and reports remain as historical results.

The requirements below explain how the stronger comparison was chosen. Widening
the indexed register bank alone could manufacture an apparent frontier advantage.

Use the best appropriate indexed variant at each population size. Direct context
storage may beat interning for small populations; allocation and reference-count
overhead must not be imposed merely to make the comparator more elaborate.

## Indexed dispatch with shared computation and storage

Keep the existing two shared wire ages. Each tick selects at most two receiver
IDs, with equal-age pin events batched. There is no per-receiver timer bank or
replicated decoder. Each receiver stores a small context ID rather than a copy
of every protocol register.

An immutable context contains protocol registers, accepted pins, and the current
drive command. A transition cache maps `(context ID, new accepted pins)` to its
successor; the old pins are already in the context. The callback program must
remain fixed during execution. Reprogramming must clear the cache. A cache hit
reuses the result at the original acceptance deadline. A miss must still meet
that deadline, including the earliest receiver's response.

Equal complete contexts share a pool entry, including when their receiver IDs
are nonadjacent. Updates change receiver-to-context IDs and population counts.
The bus command can be reduced from occupied context entries and their drive
bits. Reusing a pool slot must invalidate cache keys and destinations involving
its previous contents, or use checked generation tags. These lookup, allocation,
counting, invalidation, and multi-update costs belong in the measurement.

## The current live-context bound is R + 2

After every raw change, the frontier materializes and rebuilds all descriptors.
Every pending transition therefore uses one of the two current global raw-edge
anchors. Between raw changes, the only maturity boundaries are
`theta = t - edge_scl` and `theta = t - edge_sda`.

R disjoint interval descriptors have R minus one internal boundaries. Inserting
those two shared cuts creates at most `min(N, R + 2)` current context runs.
Consequently there are no more distinct currently live contexts than that.
The earlier `3R` count remains an upper bound on stored base/provisional versions,
but is unnecessarily loose for current live contexts.

An indexed interner can therefore cover the current contexts of a nonoverflowing
R-descriptor frontier with R + 2 live slots and two temporary update results, or
equivalent atomic reuse. This does not bound every state encountered over time.
Old or future states retained only for cache hits consume additional space and
must be budgeted or evicted. If the interner continues after the frontier would
overflow, the R + 2 guarantee no longer follows.

The bound concerns current semantic contexts, not diagnostic histories. Both
designs can use the same aggregate output transport pipeline: a common fixed
delay commutes with OR across participants. Per-participant delayed-drive
histories are unnecessary for execution under this model.

## Do not import the candidate into the comparator

A later paper review considered avoiding individual ID writes with a lazy
descriptor `(range, anchor, A, B)`: select B after a threshold crosses the
moving maturity boundary, otherwise select A. This is essentially the
frontier's one-wire, one-region case. Extending it with two cuts and cancellation
largely recreates the candidate. No inspected source established that complete
specialization with active shared-bus feedback.

This is a useful equivalence observation, not independent evidence against
originality or measured energy savings. It refutes an assumption that every
possible alternative must eagerly update each ID. It does not eliminate the
hypothesis that the frontier representation saves memory-port work compared
with a distinct optimized indexed engine. Any equivalent implementation must
be labeled as another implementation of the same representation, with its
own costs measured. The weak mapped-area result remains unchanged.

## Remaining hypothesis and one bounded test

Caching and interning challenge claims based on shared callbacks or wider
register storage. The remaining potential advantage is avoiding N receiver-ID
updates during a clean maturity sweep. Moving frontiers encode those updates
implicitly. Measure those writes and their bookkeeping, not only decoder calls.

Use one small programmable byte receive/echo workload: an eight-bit shift
register, a three-bit bit counter, and protocol phase. The stored byte must drive
later transmitted bits; the counter must select a real phase transition. This
requires meaningful live data without a truth table indexed by the entire byte,
unused padding, or unbounded software histories.

Compare the frontier and optimized indexed variants at N=8 and N=64, considering
direct storage, caching and interning. Use the same callback datapath, program storage,
input sampling model, clock, output delay, and response deadlines. Include clean
traffic, accepted and rejected glitches, the existing interior-receiver witness,
and divergent bytes followed by reconvergence. Record exact pin/state agreement,
ID/pool writes, cache misses, metadata, mapped area, timing, switching estimates,
and both designs' capacity failures. The completed experiment reports physical
flip-flop Q changes and Liberty-based cell power, rather than treating source
register assignments as equivalent memory writes. It has no separate transition
cache: each selected update evaluates the shared action datapath in one cycle.
The earlier cache experiment remains evidence against a callback-count claim.

Stop pursuing the frontier as the central hardware contribution if its advantage
disappears against this comparator at matched deadlines and supported behavior,
or requires unused state, excluded ordinary transactions, or omitted metadata.
