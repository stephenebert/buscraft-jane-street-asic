# Which circuit is under review?

The [review tag](https://github.com/stephenebert/buscraft-asic/tree/buscraft-review-50mhz-r2) selects the 50 MHz, 8×4 design in this standalone repository. Its Git history starts with a new root commit. The layout was built and verified in two earlier repositories. The [passing Tiny Tapeout run in this repository](https://github.com/stephenebert/buscraft-asic/actions/runs/48229653967) used [the tested hardware revision](https://github.com/stephenebert/buscraft-asic/tree/0412b554cc6623ad2832fab81d58c5fe47fa11fe). The review tag updates the presentation and download checksums. Its 18 hardware inputs match that revision byte for byte.

| Build | Source revision and evidence |
|---|---|
| Original engineering layout | Run `47674780883` in `stephenebert/buscraft` used revision `d4c9104f1636c4fc74d7002ef7b7c588ccdb73af`. The [engineering run record](../results/build7/hosted.json) and [physical package](current-release.md#physical-implementation) identify the files used in the timing and gate studies. |
| Rebuild in the earlier submission repository | Run `48214307554` in `stephenebert/buscraft-submission` used revision `995a49b6159b3bf4e08e0a40cc288a2d7401a6eb`. Its [official test results](fabrication/precheck/results.xml) show ten passes. The [run record](fabrication/run.json) and [fabrication guide](fabrication/README.md) preserve the evidence here. |

Both builds produced the same netlist (SHA-256 `40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a`). The LEF and DEF matched byte for byte. The GDS geometry matched after excluding timestamp records and all three SDF files matched after excluding their date headers.

The physical package preserves the 18 inputs from engineering run `47674780883` and their original checksums. I later rewrote the project description in `info.yaml` and updated its [checkout checksum](../experiments/build7/qualification-inputs.sha256). Both the release verifier and the physical-kit verifier check the exact wording change and require every other byte of those inputs to match.

The [workflow runs in this repository](https://github.com/stephenebert/buscraft-asic/actions/workflows/gds.yaml) have their own run IDs and source revisions. The [design history](archive/README.md) identifies the earlier 40 MHz layouts. The [results by origin](results.md) distinguish their original experiments from the 50 MHz reruns.
