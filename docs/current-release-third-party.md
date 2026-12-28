# Sources and licenses in the current evidence packet

The [physical verification package](current-release.md) uses IHP-Open-PDK revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008` (Apache-2.0) as recorded by Tiny Tapeout. Original cell and memory headers are retained. The [proof archive](current-release.md) includes LICENSE-IHP. The material below describes older packages.

The historical 40 MHz packet includes bootable Linux fixtures. It therefore ships
more than the earlier source-only evidence archives: kernel images, modules,
statically linked guest tools, BusyBox and initramfs images. The historical
archives and their omission records remain unchanged.

After following [the release restore guide](current-release.md), extract:

```sh
mkdir build/buscraft40-third-party
tar -xzf build/buscraft40-restored/project/build/release40-20261030-01/third-party/buscraft40-third-party-source.tar.gz \
  -C build/buscraft40-third-party
```

The supplement's `README.md` explains the source and relinking workflow.
The supplement includes the following files, each listed with its SHA-256 checksum.

- Matching complete Debian source packages for BusyBox 1.35.0 and glibc 2.36,
  including Debian patches, configurations and build scripts.
- Installed copyright and license texts, GCC runtime exception, exact package
  metadata, and the source headers used by the static build.
- Complete captured application C and local headers, with the original compiler
  and linker flags for all 22 distinct static guest and utility executables.
- A byte-identical rebuild check for all 22 executables, and a separate relinking
  demonstration using a modified copy of libc. The modified recovery guest was
  linked and inspected, not executed as an application test.

The main packet separately retains the complete pinned Linux source archive,
fixture and driver sources, configuration and build recipes. Icarus simulation
products retain their captured source and IHP cell-model notices. Keep this
source supplement with the corresponding binary evidence when sharing it.

These are packaging and reproducibility checks. They add no claim about
physical timing or silicon behavior.
