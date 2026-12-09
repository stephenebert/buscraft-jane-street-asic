# SPDX-License-Identifier: GPL-2.0-only
"""Compile exact historical IRQ handlers with an explicit serial transport shim."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
SOURCES = {
    "old": ("linux-old.c", "50bdc4d44110acb5f45670227b16b9fbbaf08527",
            "2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3"),
    "race_fix": ("linux-race-fix.c", "897120d41e7afd9da435cb00041a142aeeb53c07",
                 "d393d4293f8b560662884cf8058f6c7354568167c5476947799a2082bd881bfa"),
    "complete_fix": ("linux-complete-fix.c", "884af72c90016cfccd5717439c86b48702cbf184",
                     "a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884"),
}
LICENSE_HASH = "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def validate(cache):
    cache = Path(cache)
    notice = (cache / "Linux-GPL-2.0.txt").read_bytes()
    if sha(notice) != LICENSE_HASH:
        raise ValueError("GPL license hash mismatch")
    validated = {}
    for variant, (filename, revision, expected) in SOURCES.items():
        raw = (cache / filename).read_bytes()
        if sha(raw) != expected:
            raise ValueError("Linux source hash mismatch: " + filename)
        matches = re.findall(
            rb"^static irqreturn_t mcp23s08_irq\(int irq, void \*data\)\n\{.*?^\}\n",
            raw, re.M | re.S)
        if len(matches) != 1:
            raise ValueError("Expected one complete unchanged IRQ handler")
        validated[variant] = (raw, matches[0], revision)
    return notice, validated


def build(cache, output):
    notice, sources = validate(cache)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    shim = (HERE / "shim.c").read_bytes()
    report = {"scope": "unchanged Linux handler excerpts; transport/mutex/IRQ service shims",
              "compiler": subprocess.check_output(["cc", "--version"], text=True), "variants": {}}
    for variant, (raw, exact, revision) in sources.items():
        dest = output / variant
        dest.mkdir()
        for name, data in (("source.c", raw), ("handler.inc", exact),
                           ("shim.c", shim), ("LICENSE.GPL-2.0", notice)):
            (dest / name).write_bytes(data)
        (dest / "NOTICE.txt").write_text(
            "Linux pinctrl-mcp23s08.c at " + revision + "\n"
            "Full upstream source and original notices are in source.c.\n"
            "handler.inc is the unchanged mcp23s08_irq function.\n"
            "shim.c is separate project-authored GPL-2.0-only transport code.\n"
            "Distribute the corresponding source and GPL license with this executable.\n")
        command = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", str(dest / "shim.c"),
                   "-o", str(dest / "handler")]
        proc = subprocess.run(command, text=True, capture_output=True, timeout=30)
        (dest / "compile.log").write_text(proc.stdout + proc.stderr)
        report["variants"][variant] = dict(
            revision=revision, source_sha256=sha(raw), excerpt_sha256=sha(exact),
            shim_sha256=sha(shim), license_sha256=sha(notice), command=command,
            returncode=proc.returncode)
        (output / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
        if proc.returncode:
            raise RuntimeError("native compilation failed: " + variant)
    return report
