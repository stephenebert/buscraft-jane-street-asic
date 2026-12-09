# CMOS5L well-connectivity reproducer

**Draft, not submitted.**

Two connectivity problems reproduce with public `sg13cmos5l_inv_1` from IHP-Open-PDK
`2bbec755dc67ca3db0261c3d6163e15735d66710`. The reduced regression ran with
KLayout 0.30.4, Python 3.11 and gdstk 0.9.52. No PDK installation is needed.

The [CMOS5L deck](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/2bbec755dc67ca3db0261c3d6163e15735d66710/ihp-sg13cmos5l/libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc)
connects contacts to four active aliases without removing gate poly. These paths
join an inverter's source and drain, falsely merging VDD, output and VSS.
Cutting only `nactiv` and `pactiv` leaves bypasses through `nact_fet` and
`pact_fet`. This affects the net-dependent `NW.b` and `NW.b1` well-spacing rules.

After all four cuts, a separate hierarchy issue remains. Two instances with
physically separate VDD rails receive identical well properties,
`{0 => ["$1", "sg13cmos5l_inv_1"]}`, in deep mode. The different-net spacing
violation disappears. Flat geometry or calling `netlist.flatten` before `.nets`
catches it. This isolates an annotation problem from the diffusion shorts;
it does not establish a general KLayout defect.

The fixture places wells 1.0 µm apart, between the same-net minimum of
0.62 µm and different-net minimum of 1.80 µm. Both variants physically join VSS;
only `joined` adds a VDD bridge. Labels do not establish connections.

| Connectivity / processing | Separate `NW.b1` | Joined `NW.b1` |
| --- | --- | --- |
| Uncut, deep / flat / deep with netlist flattening | 0 | 0 |
| Four cuts, deep | 0, assertion fails | 0 |
| Four cuts, flat | 1 | 0 |
| Four cuts, deep with netlist flattening | 1 | 0 |

Eleven of 12 cases passed diagnostic assertions. Uncut cases assert the original
false merge. Every case requires `NW.b=0`; same-net probes distinguish wrong
identity from absent geometry. Passing separate-well candidates intentionally
produce a violation.

Place both accompanying files under `experiments/`, then run from the directory
containing `experiments/`:

```sh
mkdir -p build/upstream-repro
curl --fail --location \
  https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/2bbec755dc67ca3db0261c3d6163e15735d66710/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds \
  --output build/upstream-repro/stdcell.gds
python3 experiments/ihp_well_spacing_fixture.py \
  --library build/upstream-repro/stdcell.gds --output-dir build/upstream-repro
repro_dir="$(pwd)/build/upstream-repro"
repro_failed=0
for variant in separate joined; do
  for mode in uncut gatecut; do
    for control in deep:false flat:false deep:true; do
      klayout -b -r experiments/ihp_well_spacing_check.drc \
        -rd "input=$repro_dir/$variant.gds" -rd "variant=$variant" \
        -rd "mode=$mode" -rd "run_mode=${control%:*}" \
        -rd "net_flatten=${control#*:}" \
        -rd "report=$repro_dir/${variant}_${mode}_${control}.lyrdb" \
        || repro_failed=1
    done
  done
done
test "$repro_failed" -eq 0
```

The final command fails because `separate/gatecut/deep:false` retains its failing
assertion. The generator verifies the public GDS hash and units.

The minimal candidate changes only connectivity arguments, then annotation:

```ruby
connect(cont_drw, nactiv.not(gatpoly_drw))
connect(cont_drw, pactiv.not(gatpoly_drw))
connect(nact_fet.not(gatpoly_drw), cont_drw)
connect(pact_fet.not(gatpoly_drw), cont_drw)
netlist.flatten
nwell_nets = nwell_drw.nets
```

Geometric rule variables remain unchanged. See
[netlist flattening API](https://www.klayout.de/doc/manual/lvs_tweaks.html)
and [layer net annotation](https://www.klayout.de/doc/about/drc_ref_layer.html#nets).
This candidate needs review and validation across special devices and broader
layouts. These fixtures establish no full-chip runtime cause or speedup.
