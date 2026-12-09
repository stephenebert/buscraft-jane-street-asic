#!/usr/bin/env python3
"""Package notices for the declared MCP23017 Pico targets using verified local inputs.

No network access, rebuilding, tool redistribution or hardware programming.
Missing/corrupt cached upstream terms fail with an explicit error. This is an
engineering attribution check, not legal clearance or a claim of Apache-only
licensing for the complete firmware.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "demo"))
# Reuse reviewed immutable source identities and notice parsing, never fetch().
from package_firmware_notices import DOWNLOADS, GCC_REV, notice_blocks
from setup_tools import SDK_REV, TINYUSB_REV, TOOLCHAINS

from targets import TARGETS



def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def git(*args):
    return subprocess.check_output(["git", *map(str, args)], cwd=ROOT, text=True).strip()


def firmware_hashes(build):
    expected = {name + "." + extension for name in TARGETS for extension in ("elf", "bin", "uf2")}
    actual = {path.name for path in build.iterdir() if path.suffix in (".elf", ".bin", ".uf2")}
    require(actual == expected, "Missing or unexpected firmware targets/formats: " + repr(sorted(actual ^ expected)))
    require({p.name for p in build.glob("*.elf.map")} == {name + ".elf.map" for name in TARGETS},
            "Expected all declared target link maps")
    return {name: sha(build / name) for name in sorted(expected)}


def cached_inputs(cache):
    answer = {}
    for name, (url, expected) in DOWNLOADS.items():
        path = cache / name
        require(path.is_file(), "Required cached upstream notice is missing (no download attempted): " + str(path))
        require(sha(path) == expected, "Cached upstream notice digest mismatch: " + str(path))
        answer[name] = {"url": url, "sha256": expected, "cache_file": str(path)}
    return answer


def sdk_inputs(build, sdk, target):
    dependencies = sorted((build / "CMakeFiles" / (target + ".dir")).rglob("*.o.d"))
    require(bool(dependencies), "Missing compiler dependency files for " + target)
    inputs = set()
    for dep in dependencies:
        words = shlex.split(dep.read_text().replace("\\\n", ""))
        require(words and words[0].endswith(":"), "Malformed compiler dependencies: " + str(dep))
        for word in words[1:]:
            path = Path(word)
            path = (path if path.is_absolute() else build / path).resolve()
            if path.is_relative_to(sdk):
                require(path.is_file(), "Missing SDK dependency: " + str(path))
                inputs.add(path)
    link_map = build / (target + ".elf.map")
    text = link_map.read_text()
    require("Linker script and memory map" in text, "Missing link-map body: " + target)
    mapping = text.split("Linker script and memory map", 1)[1]
    for relative in re.findall(re.escape(str(sdk)) + r"/([^\s]+)\.o", mapping):
        path = sdk / relative
        require(path.is_file(), "Missing link-map SDK source: " + str(path))
        inputs.add(path)
    required = {"src/rp2_common/pico_printf/printf.c", "src/rp2_common/pico_stdio_usb/stdio_usb_descriptors.c",
                "lib/tinyusb/src/common/tusb_fifo.c"}
    relative = {str(p.relative_to(sdk)) for p in inputs}
    require(required <= relative, "Missing expected USB/printf inputs for " + target)
    require("bs2_default_padded_checksummed.S.o" in mapping, "Missing expected boot stage in " + target)
    runtime = sorted(set(re.findall(r"([^/\s]+\.a)\(([^)]+)\)", mapping)))
    require(runtime and all(archive in ("libg.a", "libc.a", "libgcc.a") for archive, _ in runtime),
            "Missing or unreviewed runtime archive in " + target)
    require(("libgcc.a", "_dvmd_tls.o") in runtime, "Expected GCC ARM runtime member missing: " + target)
    return inputs, {
        "compiler_dependencies": {str(p.relative_to(build)): sha(p) for p in dependencies},
        "link_map": {"path": link_map.name, "sha256": sha(link_map)},
        "sdk_inputs": sorted(relative), "linked_runtime_members": runtime,
    }


def newlib_notices(package, runtime_members):
    """Conservative generic/ARM candidates, not a reconstruction of Arm's build."""
    prefix = "newlib-4.5.0.20241231/"
    stems = set()
    for archive, member in runtime_members:
        if archive == "libgcc.a":
            require(member == "_dvmd_tls.o", "GCC source notice coverage needs review: " + member)
        else:
            match = re.fullmatch(r"libc_a-(.+)\.o", member)
            require(match is not None, "Unreviewed Newlib archive member: " + member)
            stems.add(match[1])
    selected, coverage = {}, {}
    for stem in sorted(stems):
        candidates = []
        for member in package.getmembers():
            if not member.isfile() or not member.name.startswith(prefix + "newlib/"):
                continue
            relative = member.name[len(prefix):]
            if Path(relative).name not in (stem + ".c", stem + ".S", "_" + stem + ".c"):
                continue
            if "/machine/" in relative and "/machine/arm/" not in relative:
                continue
            if "/sys/" in relative and "/sys/arm/" not in relative:
                continue
            candidates.append(relative)
            selected[relative] = package.extractfile(member).read()
        require(candidates, "No generic/ARM Newlib source notice candidates for " + stem)
        coverage[stem] = sorted(candidates)
    excerpts = []
    for relative, data in sorted(selected.items()):
        blocks = notice_blocks(data)
        if blocks:
            excerpts.append(relative + "\n" + "\n".join(blocks))
    require(bool(excerpts), "No Newlib runtime source notices found")
    return ("\n\n".join(excerpts) + "\n").encode(), coverage, {
        path: hashlib.sha256(data).hexdigest() for path, data in selected.items()}


def package_notices(build, output, tools_record, cache):
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": "mcp23017-pico-firmware-notices-v1", "status": "error", "files": {},
                "source_revision": git("rev-parse", "HEAD"), "build_directory": str(build),
                "network_access": False,
                "collector_inputs": {str(p.relative_to(ROOT)): sha(p) for p in
                    (Path(__file__), ROOT / "demo/package_firmware_notices.py", ROOT / "demo/setup_tools.py")}}

    def save(name, data, source):
        require(bool(data.strip()), "Empty notice: " + name)
        (output / name).write_bytes(data)
        manifest["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "source": source}

    try:
        before = firmware_hashes(build)
        manifest["firmware"] = before
        manifest["upstream_notice_cache"] = cached_inputs(cache)
        record = json.loads(tools_record.read_text())
        sdk = Path(record["pico_sdk"]).resolve()
        for checkout, revision in ((sdk, SDK_REV), (sdk / "lib/tinyusb", TINYUSB_REV)):
            require(git("-C", checkout, "rev-parse", "HEAD") == revision, "Dependency revision differs: " + str(checkout))
            require(not git("-C", checkout, "status", "--porcelain", "--untracked-files=no"),
                    "Tracked dependency changes: " + str(checkout))
        toolchain = Path(record["toolchain_bin"]).resolve().parent
        archive = toolchain.with_suffix(toolchain.suffix + ".tar.xz")
        require(sha(archive) == record["arm_archive_sha256"] and
                record["arm_archive_sha256"] in {value[1] for value in TOOLCHAINS.values()},
                "Arm toolchain archive differs from pinned source")
        require('#define _NEWLIB_VERSION "4.5.0"' in (toolchain / "arm-none-eabi/include/_newlib_version.h").read_text(),
                "Unexpected installed Newlib version")
        cmake_cache = build / "CMakeCache.txt"
        settings = dict(re.findall(r"(?m)^([^/#\n:]+):[^=\n]+=([^\n]*)$", cmake_cache.read_text()))
        require(Path(settings["PICO_SDK_PATH"]).resolve() == sdk and
                Path(settings["CMAKE_C_COMPILER"]).resolve() == (toolchain / "bin/arm-none-eabi-gcc").resolve(),
                "Build SDK/compiler paths differ from tools record")
        require(settings["PICO_BOARD"] == "pico" and settings["PICO_PLATFORM"] == "rp2040",
                "Only the reviewed Pico/RP2040 configuration is covered")
        manifest["dependencies"] = record
        manifest["tools_record_sha256"] = sha(tools_record)
        manifest["cmake_cache_sha256"] = sha(cmake_cache)
        generated = build / "generated/mcp23017_program.h"
        model = ROOT / "experiments/mcp23017_effect_firmware.py"
        generator = HERE / "generate_program.py"
        source_hash = re.search(r'^#define MP_PROGRAM_SOURCE_SHA256 "([0-9a-f]{64})"$',
                                generated.read_text(), flags=re.MULTILINE)
        require(source_hash is not None and source_hash[1] == sha(model),
                "Generated program source identity differs from the current MCP program")
        manifest["program_generation_inputs"] = {
            "generator": {"path": str(generator.relative_to(ROOT)), "sha256": sha(generator)},
            "model": {"path": str(model.relative_to(ROOT)), "sha256": sha(model)},
            "generated_header": {"path": str(generated.relative_to(build)), "sha256": sha(generated)},
            "scope": "Packaging-time source hashes and the generated header's embedded model identity; this notice collector does not regenerate or rebuild firmware.",
        }
        for name in ("LICENSE", "NOTICE"):
            save("PROJECT-" + name, (ROOT / name).read_bytes(), name)
        for name, relative in (("PICO-SDK-LICENSE.txt", "LICENSE.TXT"),
                               ("TINYUSB-LICENSE.txt", "lib/tinyusb/LICENSE"),
                               ("PICO-PRINTF-LICENSE.txt", "src/rp2_common/pico_printf/LICENSE")):
            save(name, (sdk / relative).read_bytes(), {"sdk_revision": SDK_REV, "path": relative})
        inputs, manifest["targets"], runtime = set(), {}, set()
        for target in TARGETS:
            files, evidence = sdk_inputs(build, sdk, target)
            inputs.update(files)
            runtime.update(tuple(pair) for pair in evidence["linked_runtime_members"])
            manifest["targets"][target] = evidence
        # Generated boot assembly does not retain its preprocessor dependencies.
        # Include notices from all SDK boot-stage C/assembly/header alternatives,
        # explicitly overinclusive rather than guessing which macro was selected.
        boot = sdk / "src/rp2040/boot_stage2"
        boot_inputs = {p for p in boot.rglob("*") if p.is_file() and p.suffix in (".c", ".S", ".h")}
        require(sdk / "src/rp2040/boot_stage2/boot2_w25q080.S" in boot_inputs, "Missing Pico boot stage source")
        inputs.update(boot_inputs)
        manifest["supplemental_boot_notice_inputs"] = sorted(str(p.relative_to(sdk)) for p in boot_inputs)
        excerpts, hashes = [], {}
        for path in sorted(inputs):
            data, relative = path.read_bytes(), str(path.relative_to(sdk))
            hashes[relative] = hashlib.sha256(data).hexdigest()
            tags = re.findall(r"SPDX-License-Identifier:\s*([^\r\n*]+)", data.decode())
            require(all(tag.strip() in ("BSD-3-Clause", "MIT") for tag in tags),
                    "Unreviewed SDK source license: " + relative + ": " + repr(tags))
            blocks = notice_blocks(data)
            if blocks:
                excerpts.append(relative + "\n" + "\n".join(blocks))
        require(bool(excerpts), "No SDK input notices found")
        save("SDK-SOURCE-NOTICES.txt", ("\n\n".join(excerpts) + "\n").encode(),
             {"sdk_revision": SDK_REV, "tinyusb_revision": TINYUSB_REV,
              "selection": "Union of declared target compiler dependencies, link-map sources and supplemental boot-stage source notices; may include discarded code."})
        manifest["sdk_input_sha256"] = hashes
        with tarfile.open(cache / "newlib-4.5.0.20241231.tar.gz", "r:gz") as package:
            prefix = "newlib-4.5.0.20241231/"
            save("NEWLIB-COPYING.txt", package.extractfile(prefix + "COPYING.NEWLIB").read(),
                 {"archive": "newlib-4.5.0.20241231.tar.gz", "member": "COPYING.NEWLIB"})
            notices, coverage, hashes = newlib_notices(package, runtime)
            save("NEWLIB-SOURCE-NOTICES.txt", notices,
                 {"archive": "newlib-4.5.0.20241231.tar.gz", "selection": "Generic/ARM source candidates for observed linked archive members; not the vendor's exact build recipe."})
            manifest["newlib_member_source_candidates"] = coverage
            manifest["newlib_candidate_source_sha256"] = hashes
        for name in ("GCC-COPYING3", "GCC-COPYING.RUNTIME"):
            save(name, (cache / name).read_bytes(), DOWNLOADS[name][0])
        save("GCC-RUNTIME-NOTICE.txt", ("\n".join(notice_blocks((cache / "GCC-lib1funcs.S").read_bytes())) + "\n").encode(),
             {"url": DOWNLOADS["GCC-lib1funcs.S"][0], "revision": GCC_REV})
        save("README.txt", (
            "MCP23017 Pico firmware attribution package\n\n"
            "Distribute this complete folder alongside the exact ELF/BIN/UF2 files whose\n"
            "hashes appear in manifest.json. The declared targets use project Apache-2.0 code\n"
            "and separately licensed Pico SDK, TinyUSB, pico_printf, Newlib and GCC runtime\n"
            "components. The complete firmware is not described as Apache-only.\n\n"
            "SDK source notices cover compiler dependencies and all declared link maps, plus\n"
            "a conservative union of SDK boot-stage alternatives. This may include discarded\n"
            "code and is not a live-function inventory. Newlib source notices retain generic\n"
            "and ARM candidates matching observed archive members, including included malloc\n"
            "implementation source; these are not a reconstruction of Arm's vendor build.\n"
            "Full Newlib terms are provided separately. GCC terms include the Runtime Library\n"
            "Exception. GCC texts come from the pinned 14.3.0 release; the installed Arm 14.3\n"
            "compiler identifies as 14.3.1. Newlib texts are from its 4.5.0 source release.\n\n"
            "Only local hash-verified notice cache inputs were used. No tool binaries, tool\n"
            "archives, vendor PDFs, built container image or firmware payload is copied here.\n"
            "This is an engineering packaging check, not legal clearance.\n").encode(), "packaging scope")
        linux_dir = build / "generated/controller-source"
        require((linux_dir / "LICENSE.GPL-2.0").is_file(), "Missing controller source/license bundle")
        for path in sorted(linux_dir.rglob('*')):
            if path.is_file():
                name = 'LINUX-' + str(path.relative_to(linux_dir)).replace('/', '__')
                save(name, path.read_bytes(), {'controller_source_bundle': str(path.relative_to(linux_dir))})
        for path in sorted(HERE.iterdir()):
            if path.is_file() and path.suffix in ('.c', '.h', '.py', '.txt', '.pio', '.json', '.md'):
                save('LOCAL-' + path.name, path.read_bytes(), str(path.relative_to(ROOT)))
        save('GENERATED-mcp23017_program.h', generated.read_bytes(), str(generated.relative_to(build)))
        require(firmware_hashes(build) == before, "Firmware changed during notice packaging")
        require(cached_inputs(cache) == manifest["upstream_notice_cache"], "Notice cache changed during packaging")
        manifest["firmware_unchanged"] = True
        manifest["status"] = "complete"
    except Exception as exc:
        manifest["error"] = str(exc)
        raise
    finally:
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tools-record", type=Path, default=ROOT / "build/tools/demo-tools.json")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/tools/firmware-notice-sources")
    args = parser.parse_args()
    report = package_notices(args.build_dir.resolve(), args.output.resolve(), args.tools_record.resolve(), args.cache.resolve())
    print(json.dumps({"status": report["status"], "targets": len(report["targets"]),
                      "firmware_files": len(report["firmware"]), "notice_files": len(report["files"]),
                      "output": str(args.output.resolve()), "manifest_sha256": sha(args.output.resolve() / "manifest.json")}))


if __name__ == "__main__":
    main()
