# Deliberately superseded binary-priority router

`binary_priority_top.v` is the complete, byte-identical first pin-routing
prototype top. It is retained only as a negative control for
`../route_hazard_check.py`. It is **not** normal candidate RTL and must not be
included in production or candidate compilation.

Its SHA-256 is
`9f0a64f765d6ad3ed0df6826dc087067c93e4c8b97a31e5661cf3f2428273254`.
The checker extracts its output logic, demonstrates a binary-select transition
that can suppress a running peer's output enable, and compares it with the
repaired registered-ownership design. This is an explanatory propagation-order
model, not an analog or gate-delay simulation. Retaining this source makes the
negative control reproducible without an ignored local build directory.
