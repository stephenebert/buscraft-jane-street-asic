# SPDX-License-Identifier: Apache-2.0
"""Executed through stdin inside the pinned sigrok image."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess


def channels(section):
    return re.findall(r"^- (\S+) \(", section, re.MULTILINE)


def inventory():
    table = {}
    for path in sorted(Path("/usr/share/libsigrokdecode/decoders").glob("*/pd.py")):
        # Query only decoders that consume pins directly. In the pinned CLI,
        # standalone --show can fail on stacked decoders needing an upstream bus.
        tree = ast.parse(path.read_bytes())
        cls = next(c for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "Decoder")
        inputs = next(v.value for v in cls.body if isinstance(v, ast.Assign)
                      and getattr(v.targets[0], "id", "") == "inputs")
        if "logic" not in ast.literal_eval(inputs):
            continue
        name = path.parent.name
        info = subprocess.check_output(["sigrok-cli", "-P", name, "--show"], text=True)
        if "Possible decoder input IDs:\n- logic\n" not in info:
            raise ValueError(name)
        declarations = info.split("Required channels:\n", 1)[1]
        required, rest = declarations.split("Optional channels:\n", 1)
        optional, _ = rest.split("Options:\n", 1)
        table[name] = dict(required=channels(required), optional=channels(optional),
                           sha256=sha256(path.read_bytes()).hexdigest())
    return table


if __name__ == "__main__":
    print(json.dumps(inventory(), sort_keys=True))
