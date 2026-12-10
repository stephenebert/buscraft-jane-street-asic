# Timing and power-grid records

## The earlier 50 MHz screen

I first tried a 20 ns clock on the preceding 40 MHz four-engine layout. At the slow 1.08 V, 125 °C corner, with nominal extracted RC and 8 ns of external delay in each direction, OpenSTA reported **−1.946106 ns setup slack**. The failing path started at engine 0’s falling-edge instruction SRAM and ended at the flip-flop for program-counter bit 6. The result motivated the fetch redesign. The [submitted layout’s timing table](../current-release.md#physical-implementation) gives the positive setup margins for its own route.

The [original timing report](earlier-50mhz-opensta.rpt) starts at the first result after the OpenSTA 2.7.0 banner. Its SHA-256 is `8d137b5042f1c39d3999967bc80ec404c0d41f224f550b4ebd4882fe676a23f7`. Search for `BEGIN fall_rise max` to see the path, arrival time and required time. I reran the analysis on the original extracted design. The complete output, including the banner, matched the original SHA-256 `e4710e56864131d3495df35c2c66cd6028b8645d5d105162fd7f859c2870384e`.

| Input to the earlier screen | SHA-256 |
| --- | --- |
| Four-engine gate netlist | `9176ace2fe91cd1d73ce9142c52b5f1c22fcd08b3d3acf95a4e49a14b2c2f4cb` |
| Nominal extracted SPEF | `f11c9177c756200f333f0b33f944797aa9767611f0ae28a9fa8960c1b1728ace` |
| LibreLane image containing OpenSTA | `af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469` |

## The submission power grid

The power-grid metric of 22,384 first appeared **before the SRAM power stripes were added**. OpenROAD listed 185 markers on the [power net](grid/VPWR-grid-errors.rpt) and 105 on [ground](grid/VGND-grid-errors.rpt). Together those markers identify 280 unconnected Metal4 shapes and five SRAM instances on each net. LibreLane 3.1.0.dev4 uses `librelane.steps.openroad.get_psm_error_count` to calculate the metric. It summed the lengths of the marker source descriptions and recorded 14,268 for power and 8,116 for ground.

The flow allows these intermediate findings with `ERROR_ON_PDN_VIOLATIONS` set to `false`. The [stripe step](grid/extend-power-stripes.txt) then added 50 full-height stripes on each net. After routing, [OpenROAD checked connectivity again](grid/post-route-connectivity.txt) and reported that all shapes on VPWR and VGND were connected. The final metrics still carry the earlier count. The later check establishes connectivity in the routed model. Supply integrity on silicon remains unmeasured.

The four linked reports are byte-for-byte copies from [this repository’s workflow run](https://github.com/stephenebert/buscraft-asic/actions/runs/48229653967), artifact `GDS_logs` (ID `16255959729`, SHA-256 `63719eacf4fe0ad2703a0cd6da14b6e9bfa71b4ad5c2dadc1ad2c73b03a7591f`). They come from steps 21 (GeneratePDN), 22 (ExtendPowerStripes) and 60 (IRDropReport). To check the marker totals and both final messages in your checkout, run these commands from the repository root.

```sh
grep -c '^violation type:' docs/fabrication/grid/*-grid-errors.rpt
grep 'PSM-0040' docs/fabrication/grid/post-route-connectivity.txt
```
