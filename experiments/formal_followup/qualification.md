# Development attempts

All attempts remain available under their distinct `build/formal-followup-*`
directories. The original formal experiments and evidence archives were not
modified.

- **01:** the baseline loader proof passed and its PAUSE-gate mutation produced
  a base-case counterexample. Reading Yosys's WaveJSON then failed because internal
  names contained unescaped Verilog backslashes. This was an evidence-parser
  failure; the raw tool output is retained.
- **02:** name-only normalization preserved the raw WaveJSON, and all eight jobs
  passed. Ownership mutations were checked through the full induction assertion
  set. The core mutation failed, but the returned example demonstrated stale
  register changes from a stopped state whose direction bits were nonzero.
- **03:** the stale-write property was scoped to released stopped states as well,
  and counterexample audits checked each exact mechanism. All eight jobs passed,
  including actual restart from a released state. This did not change the RTL.
- **04:** final documented run returns the induction limit from the permitted
  planning ceiling of 32 to the original ownership invocation's 12. Its two
  ownership controls already failed within that limit in earlier attempts.

A subsequent saved-source replay verifies the same final inputs in a new output
directory. Runtime and source-location-dependent log hashes may differ; property
outcomes and source hashes must agree.
