# SPDX-License-Identifier: Apache-2.0
"""Create a portable firmware lab. No build tools or external assets required."""

from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import argparse

HERE = Path(__file__).resolve().parent


def bundle():
    html = (HERE / "index.html").read_text(encoding="utf-8")
    hashes = []
    for name in ("machine.js", "examples.js", "lab.js"):
        code = (HERE / name).read_text(encoding="utf-8")
        if "</script" in code.lower():
            raise ValueError(f"unsafe inline script in {name}")
        hashes.append("'sha256-" + b64encode(sha256(code.encode()).digest()).decode() + "'")
        html = html.replace(f'<script src="{name}"></script>', f"<script>{code}</script>")
    html = html.replace(
        "default-src 'self'; script-src 'self'; style-src 'self'",
        "default-src 'none'; script-src " + " ".join(hashes) + "; style-src",
    )
    css = (HERE / "lab.css").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="lab.css">', f"<style>{css}</style>")
    for name, label in (("isa", "instruction reference"), ("controllers", "controller study")):
        html = html.replace(
            f'<a href="../../docs/{name}.md">{label}</a>', f"{label} (<code>docs/{name}.md</code>)"
        )
    if any(tag in html for tag in (' src="', ' href="', "default-src 'self'")):
        raise ValueError("unexpected external dependency")
    return html


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.parse_args().output.write_bytes(bundle().encode())
