# Build 6 prototype acceptance plan

The starting point is the private Build 5 checkout at 7b7709df03aea664d735e27b3d9fbd6297b91e3b. This is a local experiment. The two-engine design, verified layout, draft and manuscript remain the reference.

- Keep the standard 8×4 interface and 40 MHz clock. Give each of four independently loadable engines a 512 × 16 instruction SRAM. Use a fifth IHP 512 × 16 single-port macro for shared data.
- Verify selection, identity, upper-page execution and readback through the loader for all four engines. Preserve legacy behavior for engines 0 and 1 at reset. Check read-only aliases, same-engine duplicate routes and conflicting output reservations across banks. No new pins.
- Check both halves of a shared word, all addresses, same-address contention and ordering. Give each engine one reserved access every four clocks after initialization. A granted store writes once. A load retires one clock after its slot. Stop, reset, invalid instructions and watchdog expiry must not issue a spurious write. Reset and disable must scrub the shared memory before reuse.
- Run an observable four-engine workload. Exercise a sensor and a separate checker while a serial request generates a computed response and a second serial stream using data transferred through SRAM. Use independently decoded pin captures, healthy and injected-fault controls, and a recovery case. Record supported phase and rate limits.
- Check local synthesis and placement against the actual five macros. Report routing, power connectivity, timing and any unmet checks separately. Test the previous HX711 100 ns bound using the same assumptions when a route is available. Prior proofs, timing results and prechecks apply only to their original layout.
