# Three capability candidates and a streaming-editor falsifier

September 21, 2026. Follow-up after the complete SPI capability experiment.

## Decision

**No candidate in this round establishes an original, practical contribution.**
Two proposed mechanisms have close primary-source predecessors; the strongest
remaining representation claim also fails a small executable comparison.
Stop these three proposals before adding chip logic. Preserve the experiment
and source comparisons so they are not proposed again under different names.

The user has no particular physical target yet. That is not a blocker or a
reason to require a commercial-device failure: our own synthetic peers can
demonstrate an architectural capability. It does mean that no particular
device's limits should be invented to make a weak comparator appear inadequate.
No selection prediction follows from this work.

## The three proposals

### 1. Selective substitution on a live open-drain bus

Normally forward traffic between two bus segments. At a programmed read-bit
boundary, isolate the target's SDA contribution, substitute one bit, then
reconnect during SCL-low while continuing to pass clock stretching. The useful
demonstration would change one status bit while preserving the real target's
other data and timing behavior. Replacing a target-driven zero with one needs
physical isolation; attaching another driver to the same wire cannot do it.

The [LTC4316 datasheet, pages 7 and 10](https://www.analog.com/media/en/technical-documentation/data-sheets/4316fa.pdf)
already describes normally connected bus switches, selective SDA isolation,
XOR substitution of the address field, and reconnection for ACK/data. It also
discusses handover transitions during SCL-low. Its fixed address translation
is narrower than arbitrary downloaded response editing, but the proposed
isolate/substitute/reconnect mechanism itself is directly disclosed.

The strong ordinary comparator is a controlled bus switch with a programmable
monitor, or an FPGA implementing forwarding and ownership logic. A sequential
PIO relay is not the strongest transparent-path comparator. A programmable
read-field specialization could still be useful, but no distinct mechanism or
measured advantage was identified. Literal analog transparency is not claimed.

An unperformed small hardware falsifier would substitute both bit directions
in one read byte while the target starts and ends stretching near the ownership
handover. Check both segments for false START/STOP, extra clocks, ACK conflicts
and changes to unselected bits. This would test correctness, not establish
originality over the existing switch mechanism.

### 2. Preserve related edge history during a delayed reaction

Arm a monitor on edge A, capture a tag, and accept edge B only when the tag
matches and its age lies within a downloaded interval. Retain that result for
a later branch while the main program executes a delayed response. The useful
demonstration would distinguish the right acknowledgement from an unrelated
edge that occurs while ordinary microcode is waiting.

[NXP AN2933, sections 3.2, 3.4, 3.10–3.12 and 4.1.5](https://www.nxp.com/docs/en/user-guide/AN2933.pdf)
describes ordered edge capture before service, timing/acceptance windows,
retained event state and hardware actions conditional on feedback. Captured-tag
matching adds a register and equality comparator. The strong comparator is a
configurable capture channel or auxiliary state machine, not one blocked WAIT.
Multiple pending requests require corresponding state or a queue in either
design; neither gets that capacity for free.

[Dynamically Reprogrammable Runtime Monitors for Bounded-time MTL](https://arxiv.org/html/2603.19851v1)
also describes post-deployment programmable temporal monitoring in standard
cells. That paper does not establish this exact active protocol-response
circuit, but “programmable temporal history in an ASIC” is not a new broad
claim. The narrow candidate and ordinary channel can both be expressed with
`{armed, phase, captured_tag, age, hit, overflow}`. No distinct transition rule
or measured resource saving was identified. No RTL was written.

### 3. Edit unknown serial payload while preserving its checksum relationship

Pass a serial frame through, replace/invert downloaded bit positions, and
correct its trailing CRC without storing the untouched payload. Neither the
CRC seed nor the producer's final XOR need be supplied to the editor for
equal-length substitutions. Preserve an already bad frame's CRC error rather
than conceal it by generating a fresh valid checksum.

[Braun and Waldvogel, section 5](https://netfuture.ch/wp-content/uploads/2001/braun01fast-techreport.pdf)
already derives incremental CRC correction, initial-value cancellation and
preservation of errors. [RFC 3385, section 6](https://www.rfc-editor.org/rfc/rfc3385.html#section-6)
also describes the update. The strong comparator is a conventional configurable
CRC register fed the difference between incoming and emitted bits. It needs
neither whole-frame buffering nor two independent CRC engines.

There are also architectural precedents beyond bare PIO:
[EP0475631B1](https://patents.google.com/patent/EP0475631B1/en) describes
programmable serial filtering, stuffing and CRC operations, and the
[TMC8100 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/tmc8100-ds.pdf)
provides programmable CRC settings and externally triggered serial shifts.
[ADI AN-2634](https://www.analog.com/en/resources/app-notes/an-2634.html)
demonstrates CRC processing during serial reception. A missing general XOR
operation in bare PIO does not establish a new serial-processor mechanism.

## The one executable experiment

The [plan](../plans/stream-editor-experiment-plan.md) was recorded before implementation.
It tests the proposed editor against that stronger conventional datapath.
The [runner](../../../experiments/stream_editor_gate.py) deliberately gives both the
same edit controller and writable configuration; only their CRC updates are
implemented separately, as a shift/XOR expression and individual taps.
A [separate oracle](../../../experiments/stream_editor_reference.py) uses whole-message
integer polynomial division, with the producer's hidden parameters.

The [completed result](../../../results/stream_editor_gate.json) records:

- **526,336 equal one-step transitions:** every delta state and pair of
  incoming/emitted bits for two 8-bit and two 16-bit polynomial settings.
- **1,296 complete frames:** three lengths, three payload patterns, two hidden
  seeds, two final-XOR settings, three error conditions and three accepted-bit
  schedules, across the four polynomial settings.
- **267,840 accepted bits** with matching emitted bits and states, plus
  **200,880 idle-interval checks** in the event-domain model.
- All **432 clean frames** remain valid. All **864 corrupted frames** preserve
  their original CRC error syndrome. Fresh checksum recomputation would erase
  that evidence in each corrupted case.

The completed corpus exercises each of the four edit actions with both input
values, including actual one-to-zero replacements. Preserving the syndrome
does not guarantee detection of every conceivable corruption; the chosen
corruption controls have nonzero syndromes.

One 8-byte, 16-bit example makes the distinction visible:

| Incoming condition | Emitted checksum | Freshly recomputed checksum | CRC error before/after editing |
| --- | --- | --- | --- |
| Clean | `44CB` | `44CB` | `0000` / `0000` |
| Payload bit corrupted upstream | `44CB` | `90EB` | `D420` / `D420` |
| Checksum bit corrupted upstream | `45CB` | `44CB` | `0100` / `0100` |

Both the candidate and ordinary comparator produce this same behavior.
The capability is useful, but the proposed new representation is the ordinary
one. For the declared maximum length and two width modes, both need the same
logical CRC/counter allocation: a 16-bit CRC register and 10-bit position register.
Both also need the same 71 configuration bits: polynomial, width mode, length
and four position/action records. Neither buffers payload. These counts exclude
identical I/O, synchronization, loading and framing support; they are not cell
area, power or total-chip storage measurements, or a proof of minimum storage.

The state-advantage hypothesis therefore fails its predeclared gate. The
experiment does not prove that every possible editor implementation has equal
area or speed. It shows that the proposed mechanism supplies no saving over
the corresponding ordinary datapath; a future hardware claim would need a
different, specified improvement and a matched measurement.

## Scope and reproduction

This is an algebra/representation experiment, not a pin-level implementation.
Accepted-bit schedules model logical stalls; they do not establish an external
clock limit or asynchronous sampling correctness. The shared controller is
explicit and is not presented as independent RTL verification. The exhaustive
transition comparison covers four selected polynomials, not every CRC scheme.
Only substitutions preserving the input/output length are covered. Insertion
or deletion generally changes the unknown seed's contribution, so the same
claim must not be extended to those operations without a separate derivation.

Run from the repository root:

```sh
.venv/bin/python experiments/stream_editor_gate.py
```

Production RTL, earlier experiments and unrelated I2C work are preserved. This
round provides three concrete counterarguments and a reproducible rejection,
not the original contribution still being sought. A future proposal needs a
specific residual mechanism or useful measured result after comparison with
these stronger baselines; changing its name or adding another standard feature
will not resolve that missing evidence.
