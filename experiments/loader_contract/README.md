# STOP and CLEAR: loader staging contract

STOP releases the selected engine and clears its errors, but retains the
program address and staged low byte. It resets shadow routes to the active
routes. CLEAR, issued while stopped, also clears the program, address and
staged byte. Setting a program address invalidates the staged byte too.

This distinction matters if a host interrupts a partially loaded word or
route argument. To replace a program, issue STOP, CLEAR and an explicit
address, then load complete words. Stage a fresh byte immediately before a
route or paused-state write. STOP alone is not a loader flush.

With installed Icarus Verilog, from the repository root:

```sh
python3 -B experiments/loader_contract/run.py --output build/loader-contract-new
```

Alternatively supply `--iverilog /path/to/iverilog --vvp /path/to/vvp`.
The output directory must be new. Expect ten passing cases: five scenarios
on each engine. The test uses only the top-level host and protocol pins,
including ACK, error status and route readback. It tests a program word
completed across STOP, CLEAR and address invalidation, fresh loading, route
shadow rollback, and active-route preservation.

The RTL is unchanged. This is a fresh functional RTL regression, without
SDF annotation or physical measurements. It does not broaden the formal
proofs or claim every possible host sequence is safe.
