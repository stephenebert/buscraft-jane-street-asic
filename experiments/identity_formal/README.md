# Candidate ownership invariants

The identity/readback candidate passes the unchanged ownership assertions from
`formal_ownership`: joint temporal induction succeeded at length 2, with base
cases 1 and 2 proved. All six inherited reachability witnesses were reached.
Both copied defects produced the required counterexamples, and their unmodified
paired controls passed. There were no Yosys warnings or solver timeouts.

The actual candidate top, both loaders, synchronizer, reset qualification and
route/ownership state are retained in this proof. The core implementation is
replaced by the existing unconstrained-output abstraction, extended from 20 to
37 independent `anyseq` bits for the new 16-bit program data and validity output.
No ownership or memory-validity assumption is introduced. Only the initial
sample is constrained to reset for induction; the inherited bounded witnesses
separately constrain public host sequences and abstract core status.

Original `experiments/formal_ownership/` files and source guards remain untouched.
The runner snapshots them and records the exact three adapted files: abstract
core output ports/bundle, copied plan source identity fields, and copied plan
digest. Assertions, inherited runner/instrumentation, scripts, limits, host
vectors and mutation definitions remain unchanged. The candidate RTL and all
original/adapted harness files are hash-bound.

```sh
python3 -B experiments/identity_formal/run.py --output build/identity-formal-new
```

The default finds `yosys` on `PATH`; `--yosys` selects an explicit executable.
A source ZIP is supported: the report records a null commit and the exact source
hashes, rather than assigning a git identity to the export. Choose a fresh output directory and do not use Python
`-O`: inherited assertions are deliberately retained.

The first attempt is `build/identity-formal-01/`. [Retained evidence](evidence/)
includes the report, adaptation diff, source and model hashes and a complete
compressed run with logs, source snapshots, witnesses and counterexamples.

This is an unbounded ownership/route result in the stated sampled abstraction.
It does not prove the actual core's readback data, complete firmware/chip,
physical timing, CDC/metastability, pad transients or board operation.
