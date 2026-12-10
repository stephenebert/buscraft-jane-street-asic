# Fabrication evidence

The [official precheck report](precheck/results.md) lists the ten Tiny Tapeout checks on the 8 × 4 design. The [machine-readable result](precheck/results.xml) and three KLayout reports are the original files from the hosted Tiny Tapeout build. The [run record](run.json) identifies the source repository, commit, jobs, and SHA-256 digests. Tiny Tapeout recorded the same commit in the [packaged layout](commit_id.json).

I built the reviewed source in the original submission repository at commit `995a49b6159b3bf4e08e0a40cc288a2d7401a6eb`, run `48214307554`. I then created this standalone repository from the reviewed files. The [standalone repository’s run](https://github.com/stephenebert/buscraft-asic/actions/runs/48229653967) passed the same ten tests. Its [run record](submission-run-48229653967.json) identifies the archived files.

## Compare the runs

The [file comparison](comparison.json) ties the original submission run to the engineering run that produced the GDS in `Buscraft-physical.zip`. The gate netlist, DEF and LEF match byte for byte. The GDS files differ only in timestamp fields. The three delay files match after omitting the date headers.

From the repository root, check the precheck report against its recorded digest.

```sh
shasum -a 256 docs/fabrication/precheck/results.xml
```

Expected SHA-256: `aa8abd6f9774d6976b7f08742bc3ab133781e575356fe5e2ef995a3d63e5ec60`.

The [release guide](../current-release.md#physical-implementation) identifies the layout file and shows how to verify the 18 fabrication inputs against this checkout.
