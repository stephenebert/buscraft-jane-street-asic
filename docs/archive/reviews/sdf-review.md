# Retained SDF review

The corrected audit confirms that the three local and three hosted final SDF files agree with the qualified
Buscraft netlist's timed instances and connected interconnect endpoints. Each
local/hosted corner pair is byte-identical after replacing only the `DATE`
header. This establishes a useful link between the retained timing exports and
the design; it is **not an SDF simulation or proof of annotation coverage**.

## Observations

| Item | Result per SDF |
|---|---:|
| SDF version / producer / timescale | 3.0 / OpenSTA 2.7.0 / 1 ns |
| Named timed instances matched by name and cell type | 30,200 |
| Top-level interconnect entries checked for matching net endpoints | 67,028 |
| IOPATH entries | 93,207 |
| Conditional delay entries | 30,992 |
| Instances with timing-check blocks | 4,749 |
| SETUP / HOLD entries | 9,498 / 9,498 |
| RECOVERY / REMOVAL entries | 4,749 / 4,749 |
| WIDTH entries | 14,247 |
| Empty IOPATH delay slots retained | 4,749 |
| Disconnected clock-load output arcs recorded | 128 |

The declared cell corners are fast at 1.32 V / −40 °C, typical at 1.20 V / 25 °C,
and slow at 1.08 V / 125 °C. These are the existing nominal-interconnect exports;
this inventory does not add a new extraction corner or timing analysis.

The full netlist has 76,596 instances. SDF omits 46,396 instances of these six
physical or constant types: `decap_8` (18,387), `fill_1` (9,145), `fill_2` (8,323),
`decap_4` (5,753), `tiehi` (4,748), and `antennanp` (40), all with the
`sg13cmos5l_` prefix. The comparison requires the exact remaining instance set.

The 128 `clkload` outputs are absent from the netlist connection lists but have
IOPATH entries in SDF. The audit checks that they are declared library outputs
and records each exception. This matches the previously documented disconnected
clock-load annotation exception; it is not a claim of complete raw annotation.
The empty delay slots occur on reset IOPATH entries and remain unmodified.

## Reproduce

From the repository root, Python 3.9 or later:

```sh
python3 -B experiments/sdf_inventory/verify.py --output build/sdf-inventory-review
```

This restores the original files and the small checker-correction packet to a
new directory, verifies hashes and prior receipts, reproduces the original
checker defect, and reruns the corrected structural inventory. It needs no
simulation tools or network access. Seven original incorrect SDF cases are rejected: wrong
hash, corner, instance, cell type, pin, connected net and truncated syntax.
Twelve added cases reject direct and wrapped wrong pins, unknown containers,
removed interconnects, IOPATHs, conditions and timing checks, and a wrapped delay
value. Changed-content controls have their outer hashes recomputed, so they
reach structural checks. Five archive controls reject traversal, absolute names,
links and duplicate members. Allow a few minutes for the repeated real-file
checks.

- [Corrected result index](../../../results/sdf_inventory_followup.json)
- [Audit and restore instructions](../../../experiments/sdf_inventory/README.md)

## Checker correction

Review found a traversal bug: when an expression's first element was another
list, `walk()` skipped that first child. Extra parentheses could therefore hide
an incorrect pin. The original checker also reported entry counts without
requiring them, so deleting an entry could pass after its file hash was rebound.

The retained original checker reproduced ten incorrect acceptances in twelve
new real-export controls; its two direct wrong-pin controls already rejected.
The corrected checker rejects all twelve, validates the retained hierarchy and
requires the exact inventory above. It preserves all 4,749 empty reset-delay
slots and 128 documented disconnected clock-load output arcs. All six unchanged
exports still pass and their inventories match the original observations.

This is a checker repair, not a repair to the chip or generated timing data.
The original archive, sources, report and verification receipt remain unchanged
as historical records. The small follow-up packet (`results/sdf_inventory_followup_evidence.tar.gz`)
binds the corrected source and new reports while referencing that archive for
raw inputs. It does not represent the old checker as having passed the new
controls.

## Source identity and limits

The netlist hash is
`a2e9e592a68e114d3f5daf34e1c95585e80f6bb964d04e5b526b6b6575c2d061`,
matching the retained local qualification and hosted run `38198023828`, source
`5e537ad857f2fd96554e14f0e3de3108ee21ecc8`. Frozen engineering baseline
`39baefd6d366a2acd9d109141b951e8599530738` is unchanged.

The hosted SDF hashes are bound to the original execution receipt. The old
local qualification did not include SDF hashes; the local SDFs are newly
inventoried observations of its retained run directory. Their complete contents
match the hosted exports after date normalization. The supplement preserves
both sets of original bytes, rather than rewriting either date.

This parser checks retained structure, names, pins and connectivity. It does
not fully validate numeric-delay semantics, conditional expressions, library
arc completeness, simulator acceptance or actual timing-check execution.
Earlier simulator feasibility work found unsupported sequential timing checks
and conditional paths; this inventory does not resolve those limitations.
Existing gate tests are functional without SDF. No board or silicon
measurements exist.
