# Live input on the 30 previously drawn transmit roles

Use the same 30 roles in their original order (census quicknet round 34596954).
This is a harder follow-up on known formats. The byte challenge is fresh.
Use three fresh author sessions, ten consecutive roles each. Authors may read
the prior generators, tasks, ISA and public tests. They get no grading bytes.
The shared filesystem provides no security isolation. Record local commitments
and hashes. This private study has no contemporaneous public witness.

Use one engine at 50 MHz with one fixed image of at most 512 words per role.
Input is an ordinary eight-bit value clocked MSB first on UIO2 by UIO3 after START.
The peer then releases both pins. Firmware computes or encodes the role's
specified value with no loader intervention. One independent boot per value.
Grade only the response window after bus release, using the original pin map,
time scaling, named external decoder, options and semantics from census. Record
the entire input and output. No host-computed encoded fields or message selection.
Runtime conversion of an input to a pulse width or a subset of its bits is allowed
where the original task calls for it. No whole-message lookup.

First test the first ten for image fit before moving on. Stop if fewer than five
fit. Authors can debug with disclosed examples before hand-in. Freeze the first
submitted code, assembler images and unsupported roles before requesting the
first quicknet round scheduled at least 60 seconds after the final local lock.
Require two independent endpoints and verify the signature. For each role take
the first two bytes of SHA256(seed || ASCII ":" || role || uint32be(counter)),
iterating bytes from counter zero and excluding any second byte equal to the first
modulo any of 8, 10, 16, 61 or 64. Seed = SHA256(signature). No redraws.
Use the exact frozen RTL, readback and hosted functional gates. Require full trace
agreement for both inputs, correct independent decodes and rejection of swapped
expected values. Report all misses, including unsupported roles and decoder
limitations. Track repairs separately. The target is at least 20 first passes.
These are live-input transmitters, not general-purpose protocol stacks or
independently timed bus responders. No SDF or physical timing claim here.
