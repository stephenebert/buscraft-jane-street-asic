# SPDX-License-Identifier: Apache-2.0
"""Post-execution source/binary binding for the full Linux/RTL matrix.

This is explicitly a later provenance supplement. It is not a pre-execution
freeze, a reproducible binary rebuild, or independent attestation of the host.
The functional observer is separate. Existing matrix files are never changed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[2]
APPROVED = "9c7f232dc7277043b1c313fac13e7c7cedda6504"
VARIANTS = {
    "old": ("50bdc4d44110acb5f45670227b16b9fbbaf08527", "2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3"),
    "race_fix": ("897120d41e7afd9da435cb00041a142aeeb53c07", "d393d4293f8b560662884cf8058f6c7354568167c5476947799a2082bd881bfa"),
    "complete_fix": ("884af72c90016cfccd5717439c86b48702cbf184", "a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884"),
}
COMMON = {
    "pinctrl-mcp23s08.h": "77fafe1e402c3fa7a4168404fca547eb7fa7290f311c13480155c5229ca0b343",
    "pinctrl-mcp23s08_i2c.c": "f1f1dc842a5ad62b1afe24cf110de72bce361947173af2761b103efceebc13ea",
}
DEPENDENCIES = (
    "src/project.v", "src/programmable_output.v",
    "experiments/mcp23017_autonomous/tb.v",
    "experiments/transaction_lifetime/program.py",
    "experiments/robust_trigger/program.py", "tools/protocol_program.py",
)
CONDITIONS = ("none", "before", "late")


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def blob(path):
    return subprocess.check_output(["git", "show", APPROVED + ":" + path], cwd=ROOT)


def copy_bound(source, destination):
    require(source.is_file() and not source.is_symlink(), "missing/nonregular input: " + str(source))
    destination.parent.mkdir(parents=True, exist_ok=True)
    require(not destination.exists(), "refusing overwrite: " + str(destination))
    shutil.copyfile(source, destination)
    require(sha(source) == sha(destination), "copy changed: " + str(source))


def expected_image(dependencies):
    # Use only the source-approved program modules in a fresh temporary tree;
    # no peripheral, bench, saved runtime program, or expected outcome import.
    with tempfile.TemporaryDirectory(prefix="linux-rtl-approved-program-") as name:
        tree = Path(name)
        for path, content in dependencies.items():
            target = tree / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        recipe = dict(id="mcp", address=32, pointer=14, data_byte=1,
                      fall_in_byte=3, output_pin=2, output_level=1)
        code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
                "from experiments.transaction_lifetime.program import firmware;"
                "print(json.dumps(firmware(json.loads(sys.argv[2])).words))")
        result = json.loads(subprocess.check_output(
            [sys.executable, "-B", "-I", "-c", code, str(tree), json.dumps(recipe)], text=True))
        require(len(result) == 64, "approved late trigger is not 64 words")
        return result


def cpio_files(data):
    """Read regular newc entries without extracting paths or executing files."""
    result = {}
    offset = 0
    while offset + 110 <= len(data):
        header = data[offset:offset + 110]
        require(header[:6] == b"070701", "unsupported initramfs archive format")
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        offset += 110
        name = data[offset:offset + namesize - 1].decode()
        require(data[offset + namesize - 1:offset + namesize] == b"\0", "cpio name not terminated")
        offset = (offset + namesize + 3) & ~3
        if name == "TRAILER!!!":
            return result
        content = data[offset:offset + size]
        require(len(content) == size and name not in result, "truncated/duplicate initramfs member")
        result[name.removeprefix("./")] = content
        offset = (offset + size + 3) & ~3
    raise ValueError("initramfs has no trailer")


def disassemble_mutex_call(module, base, output):
    """Independently map the actual blocked stack offset to a module call."""
    image = (base / "runtime-image.txt").read_text().strip()
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", image), "runtime image is not an immutable ID")
    endpoint = Path.home() / ".docker/run/docker.sock"
    if not endpoint.exists():
        endpoint = Path("/var/run/docker.sock")
    require(endpoint.exists(), "local Docker socket required for pinned ARM64 objdump")
    command = ["docker", "--host", "unix://" + str(endpoint), "run", "--rm",
               "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--mount", "type=bind,src=" + str(module.resolve()) + ",dst=/input/driver.ko,readonly",
               image, "objdump", "-dr", "/input/driver.ko"]
    process = subprocess.run(command, text=True, capture_output=True, timeout=60)
    (output / "module-disassembly.txt").write_text(process.stdout)
    (output / "module-disassembly.stderr.txt").write_text(process.stderr)
    require(process.returncode == 0, "module disassembly failed")
    match = re.search(r"^([0-9a-f]+) <mcp23s08_get>:\n(.*?)(?=^[0-9a-f]+ <|\Z)",
                      process.stdout, re.M | re.S)
    require(match is not None, "mcp23s08_get missing from actual driver module")
    start, body = int(match[1], 16), match[2]
    relocations = re.findall(r"^\s*([0-9a-f]+): R_AARCH64_CALL26\s+mutex_lock\s*$", body, re.M)
    require(len(relocations) == 1, "mutex_lock call absent or ambiguous")
    call = int(relocations[0], 16)
    require(re.search(r"^\s*" + format(call, "x") + r":\s+[0-9a-f]+\s+bl\s", body, re.M),
            "mutex relocation is not an actual branch-and-link instruction")
    offset = call + 4 - start
    require(offset == 0x28, "observed +0x28 stack does not return from mutex_lock")
    return dict(module_sha256=sha(module), runtime_image=image, command=command,
                function_start_hex=hex(start), mutex_call_hex=hex(call),
                return_offset_hex=hex(offset), disassembly_sha256=sha(output / "module-disassembly.txt"),
                meaning="mcp23s08_get+0x28 is the return address of its mutex_lock call in this exact module")


def supplement(matrix, base, output):
    import gzip

    suite = read(matrix / "execution-summary.json")
    require(suite["status"] == "executed" and suite["sources_unchanged"], "matrix not complete")
    require(len(suite["cases"]) == 9 and {(x["variant"], x["condition"]) for x in suite["cases"]} ==
            {(v, c) for v in VARIANTS for c in CONDITIONS}, "nine unique cases required")
    output.mkdir(parents=True, exist_ok=False)
    start_hashes = {str(path.relative_to(matrix)): sha(path) for path in matrix.rglob("*")
                    if path.is_file() and output not in path.parents}
    (output / "checker.py").write_bytes(Path(__file__).read_bytes())
    current_manifest = read(matrix / "source-manifest.json")
    for name, digest in current_manifest.items():
        require(sha(matrix / "sources" / name) == digest, "matrix snapshot differs: " + name)
    dependencies = {}
    dependency_records = []
    for name in DEPENDENCIES:
        data = blob(name)
        digest = hashlib.sha256(data).hexdigest()
        require((ROOT / name).read_bytes() == data, "dependency differs from approved Git source: " + name)
        original_snapshot = matrix / "sources" / name
        if original_snapshot.exists():
            require(original_snapshot.read_bytes() == data, "runtime snapshot differs from approved dependency")
        target = output / "approved-source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        dependencies[name] = data
        dependency_records.append(dict(path=name, sha256=digest,
            in_original_matrix_snapshot=original_snapshot.exists(), approved_revision=APPROVED))
    image = expected_image(dependencies)
    (output / "approved-trigger.hex").write_text("".join(f"{word:04x}\n" for word in image))

    rebuild = read(base / "kernel-rebuild-receipt.json")
    kernel = base / "kernel-artifacts"
    for name, expected in rebuild["artifacts"].items():
        require(sha(kernel / name) == expected, "kernel rebuild artifact differs: " + name)
        copy_bound(kernel / name, output / "kernel" / name)
    configs = (kernel / "config").read_text()
    for feature in ("CONFIG_I2C=y", "CONFIG_GPIO_CDEV=y", "CONFIG_VIRTIO_CONSOLE=y",
                    "CONFIG_SERIAL_AMBA_PL011_CONSOLE=y", "CONFIG_PINCTRL_MCP23S08=m"):
        require(feature + "\n" in configs, "kernel feature missing: " + feature)

    module_manifest = read(base / "driver-modules/modules.json")
    upstream_manifest = read(base / "upstream/manifest.json")
    require(len(upstream_manifest) == 9, "unexpected upstream source inventory")
    verified_upstream = []
    for variant, (revision, c_hash) in VARIANTS.items():
        files = dict(COMMON, **{"pinctrl-mcp23s08.c": c_hash})
        for name, expected in files.items():
            matches = [r for r in upstream_manifest if r["variant"] == variant and r["file"] == name]
            require(len(matches) == 1 and matches[0]["revision"] == revision and
                    matches[0]["sha256"] == expected, "upstream manifest/source pin differs")
            source = base / "upstream" / variant / name
            require(sha(source) == expected, "upstream full file modified: " + variant + "/" + name)
            copy_bound(source, output / "upstream" / variant / name)
            verified_upstream.append(dict(variant=variant, revision=revision, file=name, sha256=expected))
        require(set(module_manifest[variant]) == {"pinctrl-mcp23s08.ko", "pinctrl-mcp23s08_i2c.ko"},
                "wrong module inventory")
        log = base / "driver-modules" / (variant + "-build.log")
        contents = log.read_text()
        for name in module_manifest[variant]:
            require(name in contents and "LD [M]" in contents, "missing module link record")
            require(sha(base / "driver-modules" / variant / name) == module_manifest[variant][name],
                    "module differs from build receipt")
            copy_bound(base / "driver-modules" / variant / name, output / "modules" / variant / name)
        copy_bound(log, output / "build-records" / log.name)
    require(len({module_manifest[v]["pinctrl-mcp23s08_i2c.ko"] for v in VARIANTS}) == 1,
            "common I2C transport binaries differ across variants")
    require(len({module_manifest[v]["pinctrl-mcp23s08.ko"] for v in VARIANTS}) == 3,
            "three variant driver binaries were not distinct")
    blocked_location = disassemble_mutex_call(
        base / "driver-modules/race_fix/pinctrl-mcp23s08.ko", base, output)

    archive = base / "linux-50bdc4d.tar.gz"
    download = read(base / "kernel-download.json")
    require(sha(archive) == download["sha256"], "full source archive differs from retained download")
    require(download["url"].endswith(VARIANTS["old"][0]), "wrong base kernel source URL")
    with tarfile.open(archive, "r:gz") as package:
        prefix = package.getmembers()[0].name.split("/")[0]
        for leaf in ("COPYING", "LICENSES/preferred/GPL-2.0",
                     "drivers/pinctrl/pinctrl-mcp23s08.c",
                     "drivers/pinctrl/pinctrl-mcp23s08.h",
                     "drivers/pinctrl/pinctrl-mcp23s08_i2c.c"):
            content = package.extractfile(prefix + "/" + leaf).read()
            if leaf.startswith("drivers/"):
                require(content == (base / "upstream/old" / Path(leaf).name).read_bytes(),
                        "base archive driver differs from pinned full source")
            else:
                target = output / "licenses" / Path(leaf).name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

    records = []
    fixture_hashes, guest_hashes = set(), set()
    for execution in suite["cases"]:
        variant, condition = execution["variant"], execution["condition"]
        case = matrix / (variant + "-" + condition)
        require(read(case / "execution.json") == execution, "per-case receipt differs from matrix")
        require(execution["kernel_sha256"] == rebuild["artifacts"]["Image"], "executed kernel identity differs")
        require(sha(case / "initramfs.cpio.gz") == execution["initramfs_sha256"], "initramfs changed")
        packed = cpio_files(gzip.decompress((case / "initramfs.cpio.gz").read_bytes()))
        expected_binaries = dict(module_manifest[variant], **{
            "regmap-i2c.ko": rebuild["artifacts"]["regmap-i2c.ko"],
            "kernel_fixture.ko": execution["fixture_sha256"], "guest": execution["guest_sha256"]})
        for name, expected in expected_binaries.items():
            require(sha(case / "rootfs" / name) == expected, "rootfs binary changed: " + name)
            require(hashlib.sha256(packed[name]).hexdigest() == expected,
                    "actual initramfs binary does not match its expected source variant")
        require(packed["init"] == (case / "rootfs/init").read_bytes(), "initramfs entry script differs")
        commands = read(case / "commands.json")
        qemu = commands["qemu"]
        require(qemu[qemu.index("-kernel") + 1].endswith("/kernel-artifacts/Image"), "unexpected boot kernel")
        require(qemu[qemu.index("-initrd") + 1].endswith(case.name + "/initramfs.cpio.gz"), "wrong boot initramfs")
        require(qemu[qemu.index("-nic") + 1] == "none", "guest network enabled")
        obs = read(case / "wire/observations.json")
        if condition == "late":
            require(obs["program_words"] == image, "late execution is not exact approved 64-word firmware")
        fixture_hashes.add(execution["fixture_sha256"])
        guest_hashes.add(execution["guest_sha256"])
        records.append(dict(variant=variant, condition=condition,
            kernel_sha256=execution["kernel_sha256"], initramfs_sha256=execution["initramfs_sha256"],
            binaries=expected_binaries, commands_sha256=sha(case / "commands.json"),
            observations_sha256=sha(case / "wire/observations.json")))
    require(len(fixture_hashes) == len(guest_hashes) == 1, "fixture or guest changed across source variants")
    for leaf in ("kernel_fixture.ko", "guest"):
        copy_bound(matrix / "old-none/rootfs" / leaf, output / "common-guest" / leaf)
    for leaf in ("kernel-download.json", "kernel-build-receipt.json", "kernel-rebuild-receipt.json",
                 "kernel-rebuild-0.log", "kernel-rebuild-1.log", "packages.txt", "runtime-image.txt",
                 "driver-modules/modules.json", "upstream/manifest.json", "plan-freeze.json"):
        copy_bound(base / leaf, output / "build-records" / leaf)
    final_hashes = {str(path.relative_to(matrix)): sha(path) for path in matrix.rglob("*")
                    if path.is_file() and output not in path.parents}
    require(start_hashes == final_hashes, "matrix files changed during supplemental check")
    inventory = {str(path.relative_to(output)): sha(path) for path in output.rglob("*") if path.is_file()}
    return dict(schema="full-linux-rtl-postrun-provenance-v1", status="passed",
        verified_at_utc=datetime.now(timezone.utc).isoformat(),
        approved_existing_source=APPROVED, existing_dependencies=dependency_records,
        expected_late_firmware_sha256=sha(output / "approved-trigger.hex"),
        upstream=verified_upstream, cases=records, supplemental_sha256=inventory,
        blocked_mutex_location=blocked_location,
        full_source_archive=dict(path=str(archive), sha256=download["sha256"],
                                 copied=False, preserved_as_separate_input=True),
        original_matrix_files_unchanged=True, original_matrix_inventory_sha256=
            hashlib.sha256(json.dumps(start_hashes, sort_keys=True).encode()).hexdigest(),
        limits=["Post-execution inspection; omitted dependencies were not retroactively frozen before execution.",
                "Current omitted dependencies match the approved historical Git version; no intervening edits are asserted.",
                "Build logs and recorded binaries establish retained provenance, not a fresh reproducible binary rebuild.",
                "Same complete kernel for all cases, with three complete upstream MCP driver revisions.",
                "Functional wire and Linux outcome checks belong to the separate independent observer."])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--base", type=Path, default=ROOT / "build/linux-integration-01")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    matrix, output = args.matrix.resolve(), args.output.resolve()
    require(not output.exists(), "supplement already exists")
    try:
        result = supplement(matrix, args.base.resolve(), output)
    except Exception as error:
        if output.exists():
            (output / "failure.json").write_text(json.dumps(dict(status="failed", error=repr(error)), indent=2) + "\n")
        raise
    (output / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(dict(status=result["status"], cases=len(result["cases"]),
                         dependencies=len(result["existing_dependencies"]))))


if __name__ == "__main__":
    main()
