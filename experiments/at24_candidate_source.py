"""Build local edits to three pinned AT24 helpers, without downloading anything.

This adapter deliberately accepts only edits inside the three helpers supported
by at24_driver_source. Everything outside them must match a verified old/fixed
reference byte for byte. Thus changing a macro, include, conditional guard, type,
wrapper or other function cannot silently produce a test of different code.
This is a native, shimmed one-byte workload, not a general Zephyr build.
Importing the module neither compiles nor executes candidate code.
"""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from experiments import at24_driver_source as upstream


ROOT = Path(__file__).resolve().parents[1]
COMPILE_TIMEOUT_SECONDS = 30


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _parts(payload):
    """Return exact helpers and a fingerprintable representation of excluded text."""
    source = payload.decode("utf-8")
    extracted, records = [], []
    exterior = source
    for name in upstream.FUNCTIONS:
        exact, record = upstream._extract(source, name)
        # Do not selectively preprocess a body after discarding its translation
        # unit. Conservative rejection also covers comment/string occurrences,
        # digraph/trigraph directive introducers, and continuation tricks.
        if any(token in exact for token in ("#", "%:", "??=")):
            raise ValueError("Preprocessor syntax inside candidate helper is unsupported: " + name)
        extracted.append(exact)
        record = dict(record)
        record.pop("body_modified")  # Would incorrectly imply unchanged upstream code.
        record["extracted_bytes_unchanged_from_candidate"] = True
        records.append(record)
        exterior = exterior.replace(exact, "/* selected helper: " + name + " */\n", 1)
    return source, extracted, records, exterior.encode("utf-8")


def build_candidate(output_dir, candidate_path, source_dir):
    """Compile exact candidate helper bytes; return and save their provenance.

    output_dir must be fresh and below this repository's build directory.
    source_dir is the existing verified offline old/fixed/license cache. Failed
    builds remain available for inspection. Candidate programs are never run
    here. Callers must bound execution of these user-supplied native programs.
    """
    output_dir = Path(output_dir).resolve()
    if (ROOT / "build").resolve() not in output_dir.parents:
        raise ValueError("Native candidate artifacts must be below build/")
    output_dir.mkdir(parents=True, exist_ok=False)
    candidate_path = Path(candidate_path).resolve()
    source_dir = Path(source_dir).resolve()
    candidate_bytes = candidate_path.read_bytes()
    directory = output_dir / "candidate"
    directory.mkdir()
    local_source = directory / "eeprom_at2x.c"
    local_source.write_bytes(candidate_bytes)
    cached = upstream._read_source_cache(source_dir)
    source, functions, records, exterior = _parts(candidate_bytes)
    references = {}
    matching_exteriors = []
    matching_full_sources = []
    for variant, info in upstream.SOURCES.items():
        raw = cached[variant + "/eeprom_at2x.c"]
        _, ref_functions, _, ref_exterior = _parts(raw)
        references[variant] = dict(info, exterior_sha256=_sha(ref_exterior),
                                  selected_function_sha256={name: _sha(text.encode("utf-8"))
                                      for name, text in zip(upstream.FUNCTIONS, ref_functions)})
        if exterior == ref_exterior:
            matching_exteriors.append(variant)
        if candidate_bytes == raw:
            matching_full_sources.append(variant)
    if not matching_exteriors:
        raise ValueError("Unsupported edits outside the three selected AT24 helpers; "
                         "macros, includes, conditional guards, types and wrappers must "
                         "match a pinned reference exactly")
    header_match = re.match(r"/\*.*?\*/\n", source, re.S)
    if header_match is None or "Vestas Wind Systems" not in header_match.group(0):
        raise ValueError("Expected upstream attribution header was not found")
    header = header_match.group(0)
    (directory / "excluded-source.txt").write_bytes(exterior)
    for record in records:
        record["matches_reference_helpers"] = [variant for variant, reference in references.items()
            if reference["selected_function_sha256"][record["name"]] == record["sha256"]]
    generated = (header + "\n/* Exact excerpts from the supplied local candidate.\n"
                 " * Candidate modifications are not attributed to upstream Zephyr.\n"
                 " * Only the three listed helper bodies are compiled with the native shim.\n"
                 " * See ../manifest.json and ../LICENSE.Apache-2.0. */\n\n"
                 + "\n".join(functions))
    extracted_path = directory / "at24_driver_extracted.inc"
    extracted_path.write_bytes(generated.encode("utf-8"))
    license_path = output_dir / "LICENSE.Apache-2.0"
    license_path.write_bytes(cached["LICENSE.Apache-2.0"])
    shim_bytes = upstream.SHIM.read_bytes()
    local_shim = output_dir / "at24_driver_shim.c"
    local_shim.write_bytes(shim_bytes)
    (output_dir / "ATTRIBUTION.txt").write_text(
        "Zephyr AT24 base: Copyright (c) 2019 Vestas Wind Systems A/S.\n"
        "SPDX-License-Identifier: Apache-2.0. See LICENSE.Apache-2.0.\n"
        "This build uses a locally supplied candidate, which may modify the three\n"
        "extracted helpers. Such modifications are not represented as upstream code.\n"
        "The candidate and exact extracted bytes, verified reference identities,\n"
        "and unchanged native shim identity are recorded in manifest.json.\n"
        "The shim's historical unchanged-upstream comments describe its original\n"
        "use; this manifest explicitly identifies this candidate build instead.\n",
        encoding="utf-8")
    compiler = shutil.which("cc")
    if compiler is None:
        raise RuntimeError("A local C compiler named cc is required")
    compiler_path = Path(compiler).resolve()
    compiler_version = subprocess.check_output(
        [str(compiler_path), "--version"], text=True, timeout=COMPILE_TIMEOUT_SECONDS).strip()
    flags = ["-std=c99", "-O0", "-Wall", "-Wextra", "-Werror", "-Wno-sign-compare"]
    executable = directory / "at24-driver"
    command = ([str(compiler_path)] + flags + ["-I", str(directory),
               '-DDRIVER_VARIANT="candidate"', str(local_shim), "-o", str(executable)])
    record = {
        "schema": "at24-candidate-source-v1", "status": "compiling",
        "protocol": "at24-stdio-v1", "paths": {},
        "source_input": {"mode": "local-candidate-offline-reference", "path": str(candidate_path),
                         "reference_directory": str(source_dir)},
        "sources": {"candidate": {
            "origin": "user-supplied local file", "sha256": _sha(candidate_bytes),
            "bytes": len(candidate_bytes), "local_source": str(local_source),
            "matches_complete_reference_sources": matching_full_sources,
            "modified_relative_to_all_references": not matching_full_sources,
            "extracted_functions": records, "extracted_source": str(extracted_path),
            "extracted_source_sha256": _sha(generated.encode("utf-8")),
            "exterior_sha256": _sha(exterior), "exterior_path": str(directory / "excluded-source.txt"),
            "matches_reference_exteriors": matching_exteriors, "compile_command": command,
        }},
        "references": references,
        "compiler": {"path": str(compiler_path), "version": compiler_version,
                     "sha256": _sha(compiler_path.read_bytes()), "flags": flags,
                     "timeout_seconds": COMPILE_TIMEOUT_SECONDS},
        "shim_sha256": _sha(shim_bytes),
        "builder_sha256": _sha(Path(__file__).read_bytes()),
        "upstream_extractor_sha256": _sha(Path(upstream.__file__).read_bytes()),
        "license": {"sha256": upstream.LICENSE_SHA256, "path": str(license_path)},
        "workload": {"bus_addr": 0x50, "word_addr": 3, "write_byte": 0xCA,
                     "initial_read_buffer": 0x35, "size": 16, "pagesize": 1,
                     "addr_width": 8, "timeout_ms": 4},
        "limits": [
            "Only edits within three selected helpers in the pinned AT24 source layout are accepted.",
            "All other translation-unit bytes must match a verified old/fixed reference exactly.",
            "The selected helpers are compiled unconditionally; original AT24/AT25 build selection is not tested.",
            "Preprocessor syntax in selected helpers is rejected, including conservative comment/string matches.",
            "Native shim structures and callbacks are not a Zephyr ABI or a full kernel/board build.",
            "Mutex, write protection, other wrappers, actual hardware controller and target CPU timing are omitted.",
            "Only one-byte address-0x50/word-3 transfers, 8-bit address width, 4 ms timeout and 1 ms sleep requests are supported.",
            "Compilation does not establish driver correctness; callers must run bounded pin-level regression cases.",
            "Candidate modifications are local user code, with no claim that upstream approved or authored them.",
            "Sign-compare warnings are suppressed for the inherited offset arithmetic.",
        ],
    }
    manifest_path = output_dir / "manifest.json"

    def save():
        manifest_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    save()
    try:
        compiled = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=COMPILE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as exc:
        log = exc.stdout or b""
        if isinstance(log, bytes):
            log = log.decode("utf-8", errors="replace")
        (directory / "compiler.log").write_text(log, encoding="utf-8")
        record.update(status="compile-timeout", timed_out=True)
        save()
        raise RuntimeError("Candidate compilation timed out; see " + str(directory / "compiler.log")) from exc
    (directory / "compiler.log").write_text(compiled.stdout, encoding="utf-8")
    record.update(status="compiled" if compiled.returncode == 0 else "compile-failed",
                  compile_returncode=compiled.returncode, timed_out=False)
    if compiled.returncode == 0:
        record["paths"]["candidate"] = str(executable)
        record["sources"]["candidate"]["executable_sha256"] = _sha(executable.read_bytes())
    save()
    if compiled.returncode != 0:
        raise RuntimeError("Candidate helper compilation failed; see " + str(directory / "compiler.log"))
    return record
