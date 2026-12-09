"""Build authentic Zephyr AT24 helpers around the published retry-loop fix.

Only three unchanged upstream C functions are extracted. The adjacent shim
replaces platform types, I2C transport and scheduling; it does not run Zephyr.
Copied/downloaded sources, extracts, Apache license and native binaries stay
in build/.
Importing this module does not fetch, compile or execute anything.

build_drivers(output_dir, source_dir=None) returns a JSON-serializable manifest
and writes the same object to output_dir/manifest.json. Its paths.old and
paths.fixed entries are independent executables. stdout is the at24-stdio-v1 JSON request stream;
stdin responses are documented in at24_driver_shim.c. Building does not execute
either driver. Commit experiment inputs before calling this function.
An explicit source_dir supplies the pinned raw files without network fallback.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "experiments" / "at24_driver_shim.c"
UPSTREAM_PATH = "drivers/eeprom/eeprom_at2x.c"
FIX = "62a13fb03b84ab618e6f2a26e36b90d2fcddfb83"
SOURCES = {
    "old": {
        "commit": "41279af8a416e45b26a08550a3fe882d4aabba5a",
        "sha256": "c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197",
    },
    "fixed": {
        "commit": FIX,
        "sha256": "b71966010a9aec3865c13943a5b6f31d18fcbf1aaf46b193182cbcd97318da0f",
    },
}
LICENSE_SHA256 = "c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08"
FUNCTIONS = (
    "eeprom_at2x_limit_write_count",
    "eeprom_at24_write",
    "eeprom_at24_read",
)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _download(url, expected_hash, destination):
    with urllib.request.urlopen(url, timeout=30) as response:
        data = response.read()
    if _sha(data) != expected_hash:
        raise RuntimeError("Upstream source hash mismatch: " + url)
    destination.write_bytes(data)
    return data


def _read_source_cache(source_dir):
    """Validate every offline input before invoking a compiler or copying bytes."""
    expected = {"LICENSE.Apache-2.0": LICENSE_SHA256}
    expected.update({variant + "/eeprom_at2x.c": info["sha256"]
                     for variant, info in SOURCES.items()})
    payloads = {}
    for name, digest in expected.items():
        path = source_dir / name
        data = path.read_bytes()
        if _sha(data) != digest:
            raise RuntimeError("Offline source hash mismatch: " + str(path))
        payloads[name] = data
    return payloads


def _extract(source, name):
    pattern = (r"^static (?:size_t|int) " + re.escape(name)
               + r"\([^)]*\)\n\{.*?^\}\n")
    matches = list(re.finditer(pattern, source, re.M | re.S))
    if len(matches) != 1:
        raise RuntimeError("Expected one exact upstream function: " + name)
    match = matches[0]
    exact = match.group(0)
    return exact, {
        "name": name,
        "start_line": source.count("\n", 0, match.start()) + 1,
        "end_line": source.count("\n", 0, match.end()),
        "sha256": _sha(exact.encode("utf-8")),
        "bytes": len(exact.encode("utf-8")),
        "body_modified": False,
    }


def build_drivers(output_dir, source_dir=None):
    """Build (but do not execute) old/fixed helpers; return their manifest.

    output_dir must be a fresh directory under this repository's ignored
    build/ directory. Each failed attempt remains intact for inspection.
    source_dir, when supplied, must contain LICENSE.Apache-2.0 and the old/
    and fixed/ eeprom_at2x.c files with the same hashes as the online sources.
    Invalid offline inputs fail before any compiler invocation; no download
    is attempted when source_dir is supplied.
    """
    output_dir = Path(output_dir).resolve()
    if (ROOT / "build").resolve() not in output_dir.parents:
        raise ValueError("Native source/build artifacts must be below build/")
    output_dir.mkdir(parents=True, exist_ok=False)
    source_dir = None if source_dir is None else Path(source_dir).resolve()
    cached = None if source_dir is None else _read_source_cache(source_dir)
    compiler = shutil.which("cc")
    if compiler is None:
        raise RuntimeError("A local C compiler named cc is required")
    compiler = str(Path(compiler).resolve())
    compiler_version = subprocess.check_output(
        [compiler, "--version"], text=True, timeout=30).strip()
    license_url = ("https://raw.githubusercontent.com/zephyrproject-rtos/zephyr/"
                   + FIX + "/LICENSE")
    license_path = output_dir / "LICENSE.Apache-2.0"
    if cached is None:
        _download(license_url, LICENSE_SHA256, license_path)
    else:
        license_path.write_bytes(cached["LICENSE.Apache-2.0"])
    shim_bytes = SHIM.read_bytes()
    local_shim = output_dir / "at24_driver_shim.c"
    local_shim.write_bytes(shim_bytes)
    flags = ["-std=c99", "-O0", "-Wall", "-Wextra", "-Werror",
             "-Wno-sign-compare"]
    provenance = {
        "protocol": "at24-stdio-v1",
        "fix_commit": FIX,
        "fix_url": "https://github.com/zephyrproject-rtos/zephyr/commit/" + FIX,
        "paths": {},
        "sources": {},
        "source_input": {"mode": "download" if cached is None else "offline",
                         "directory": None if source_dir is None else str(source_dir)},
        "compiler": {"path": compiler, "version": compiler_version,
                     "sha256": _sha(Path(compiler).read_bytes()), "flags": flags},
        "shim_sha256": _sha(shim_bytes),
        "builder_sha256": _sha(Path(__file__).read_bytes()),
        "license": {"url": license_url, "sha256": LICENSE_SHA256,
                    "path": str(output_dir / "LICENSE.Apache-2.0")},
        "workload": {"bus_addr": 0x50, "word_addr": 3, "write_byte": 0xCA,
                     "initial_read_buffer": 0x35, "size": 16, "pagesize": 1,
                     "addr_width": 8, "timeout_ms": 4},
        "limits": [
            "Three unchanged upstream functions with minimal standalone type layouts.",
            "Native CPU C execution, not a Zephyr kernel or target-CPU simulation.",
            "I2C and scheduler callbacks are supplied by the pin-level experiment.",
            "The shim calls the internal write/read helpers directly, omitting mutex and write-protect wrappers.",
            "One byte write/read only; no alternate address widths or page transfers.",
            "Every uptime query uses the parent simulator's clock; sleep never blocks for virtual time.",
            "Sign-compare warnings suppressed for unchanged upstream offset arithmetic.",
        ],
    }
    for variant, info in SOURCES.items():
        directory = output_dir / variant
        directory.mkdir()
        url = ("https://raw.githubusercontent.com/zephyrproject-rtos/zephyr/"
               + info["commit"] + "/" + UPSTREAM_PATH)
        source_path = directory / "eeprom_at2x.c"
        if cached is None:
            payload = _download(url, info["sha256"], source_path)
        else:
            payload = cached[variant + "/eeprom_at2x.c"]
            source_path.write_bytes(payload)
        source = payload.decode("utf-8")
        copyright_match = re.match(r"/\*.*?\*/\n", source, re.S)
        if copyright_match is None or "Vestas Wind Systems" not in copyright_match.group(0):
            raise RuntimeError("Expected upstream copyright header was not found")
        exact_functions, function_provenance = [], []
        for name in FUNCTIONS:
            exact, record = _extract(source, name)
            exact_functions.append(exact)
            function_provenance.append(record)
        generated = (copyright_match.group(0)
                     + "\n/* Exact functions extracted from " + info["commit"]
                     + "/" + UPSTREAM_PATH + ".\n"
                     + " * Platform declarations and main are in the separately attributed shim.\n"
                     + " * See ../LICENSE.Apache-2.0. Function bodies are unchanged. */\n\n"
                     + "\n".join(exact_functions))
        extracted_path = directory / "at24_driver_extracted.inc"
        extracted_path.write_text(generated, encoding="utf-8")
        executable = directory / "at24-driver"
        command = ([compiler] + flags + ["-I", str(directory),
                   '-DDRIVER_VARIANT="' + variant + '"',
                   str(local_shim), "-o", str(executable)])
        completed = subprocess.run(command, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, timeout=30)
        (directory / "compiler.log").write_text(completed.stdout, encoding="utf-8")
        if completed.returncode != 0:
            raise RuntimeError("Native helper compilation failed; see "
                               + str(directory / "compiler.log"))
        provenance["paths"][variant] = str(executable)
        provenance["sources"][variant] = {
            "commit": info["commit"], "url": url, "path": UPSTREAM_PATH,
            "sha256": info["sha256"], "bytes": len(payload),
            "local_source": str(directory / "eeprom_at2x.c"),
            "extracted_functions": function_provenance,
            "extracted_source_sha256": _sha(generated.encode("utf-8")),
            "executable_sha256": _sha(executable.read_bytes()),
            "compile_command": command,
        }
    (output_dir / "ATTRIBUTION.txt").write_text(
        "Zephyr EEPROM driver excerpts: Copyright (c) 2019 Vestas Wind Systems A/S.\n"
        "SPDX-License-Identifier: Apache-2.0. See LICENSE.Apache-2.0.\n"
        "Upstream paths, revisions and hashes are recorded in manifest.json.\n"
        "Only the surrounding native shim/build harness are project additions;\n"
        "the three extracted function bodies are unchanged.\n", encoding="utf-8")
    (output_dir / "manifest.json").write_text(
        json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return provenance


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path,
                        help="Use verified local raw driver sources; never download")
    arguments = parser.parse_args()
    print(json.dumps(build_drivers(arguments.output, arguments.source_dir), indent=2))
