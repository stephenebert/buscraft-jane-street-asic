# Check the bytes Linux will boot

A review of the Linux test fixtures found a gap in the saved-payload checker. It compared file contents without checking whether the archive entry was a regular file, and stopped at the first archive trailer. A synthetic archive could therefore retain the expected bytes while changing `guest` into a symlink, or append another archive that the checker never examined. This was a checker defect. It does not show that a recorded Linux experiment booted the wrong program.

The additive [boot checker](../../../tools/boot_payload.py) reads the whole decompressed stream. It accepts regular files, directories, normal interpreter symlinks and nonoverlapping concatenated newc archives. It rejects repeated canonical paths, hard links and other unsupported member types, incomplete records and trailing non-padding. Every member must have directory ancestors already present in the stream. This prevents an unlisted entry from following a symlink and replacing a checked file. Non-directory members cannot use directory-suffixed names. Required executables must be regular files with execute permissions. Expected symlink targets, including `bin/sh`, can also be checked. Replacing a pathname in a later archive is a Linux feature, but deliberately unsupported by this audit policy.

The stricter check passed on all 36 retained boot images: 24 GPIO cases, seven sensor cases and five recovery cases, including the intentional stale-payload control. It checked 223 regular payloads and 432 symlink targets against the intended root filesystems. Guest and module hashes were additionally bound to the experiments' frozen binary manifests or build receipts. The five recovery cases passing this payload check does not turn the stale-payload experiment into a functional success; that case still exposes the intended bad retry. This was a new audit of retained bytes, not a new Linux run.

Run this check alongside the experiment's existing functional observer after each fresh local execution:

```sh
python3 -B tools/boot_payload.py \
  --archive /path/to/case/initramfs.cpio.gz \
  --expected /path/to/expected-boot-files.json \
  --output /path/to/new-boot-audit.json
```

The expected manifest maps names to frozen file hashes, with optional modes and execute requirements. A symlink uses `target` instead of `sha256`:

```json
{
  "guest": {"sha256": "<hash from the guest build receipt>", "executable": true},
  "kernel_fixture.ko": {"sha256": "<hash from the fixture build receipt>"},
  "init": {"sha256": "<hash of the intended init script>", "executable": true},
  "bin/sh": {"target": "busybox"}
}
```

Use the experiment's binary manifest and intended root filesystem to prepare this file before accepting the boot archive. Do not derive expected hashes or symlink targets from that archive. Include the actual program, module, initialization script and interpreter dependencies used by the case. Exact numeric `mode` values may also be supplied. An unavailable archive is an input error; malformed readable archives receive a failed receipt. Earlier receipts are never overwritten.

Run the portable rejection controls with:

```sh
python3 -B -m pytest -q test/test_boot_payload_provenance.py
```

[The review receipt](../../../results/boot_payload_review_20261028.json) identifies the checker, tests and small evidence packet (`results/boot_payload_review_20261028_evidence.tar.gz`, not included). The packet contains the pre-fix synthetic reproduction, copied checker source, expected manifests, test log and all 36 audit receipts. It deliberately omits the large real boot images. Restoring this packet verifies saved metadata; rechecking actual payloads requires those images or a fresh experiment run. The first additive checker revision is retained in the packet: independent review caught missing record-order and pathname-suffix checks before finalizing it. The older hash-pinned checkers and historical archives remain unchanged and retain their original scope.
