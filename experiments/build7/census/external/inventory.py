# SPDX-License-Identifier: Apache-2.0
"""Recreate the pin decoder catalogue with the repository's Debian image."""
import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
RECIPE = HERE.parents[2] / "independent_i2c_decoder/Dockerfile"
TAG = "protocol-independent-i2c:" + sha256(RECIPE.read_bytes()).hexdigest()[:16]
MEASUREMENTS = {"counter", "graycode", "guess_bitrate", "jitter", "parallel",
                "signature", "timing"}
ALTERNATIVES = {"ac97": ("out", "in"), "spi": ("miso", "mosi"), "uart": ("rx", "tx")}


@lru_cache(maxsize=1)
def image():
    return subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", TAG], text=True
    ).strip()


def offline(*args, payload, timeout=90):
    """Pass bytes over stdin. No workspace directory is mounted."""
    command = ["docker", "run", "--rm", "--network", "none", "--read-only",
               "--memory", "1g", "--cpus", "2", "--tmpfs", "/tmp", "-i", image(), *args]
    result = subprocess.run(command, input=payload, capture_output=True, timeout=timeout)
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f"decoder status {result.returncode}: "
                           + result.stderr.decode(errors="replace")[:2048])
    return result.stdout


def collect():
    raw = offline("python3", "-", payload=(HERE / "probe.py").read_bytes())
    table = json.loads(raw)
    for name, item in table.items():
        if name in MEASUREMENTS:
            reason = "measurement or generic bus"
        elif name == "ieee488":
            reason = "parallel requires 10 pins, serial duplicates iec"
        elif len(item["required"]) > 8:
            reason = f"requires {len(item['required'])} pins"
        else:
            reason = "eligible"
        item["status"] = reason
        item["one_of"] = list(ALTERNATIVES.get(name, ()))
    return table


def render(table):
    eligible = sum(item["status"] == "eligible" for item in table.values())
    text = [
        "# External decoder inventory", "",
        f"{eligible} of {len(table)} raw logic decoders are candidates on eight pads. "
        "Eligibility is a pin-count screen. It does not establish working firmware, "
        "timing, or even a useful decode for a particular trace.", "",
        "The first channel column follows the decoder's declared inputs. The second "
        "adds runtime alternatives. In the parallel mode of ieee488 the decoder "
        "checks for all eight data bits, DAV and ATN. Its other mode reads the same "
        "serial IEC bus listed separately. The gpib decoder requires all 16 lines. "
        "Optional channels and decoder hashes are in [inventory.json](inventory.json).", "",
        "| Decoder | Required by declaration | Also supply one of | Screen |",
        "|---|---|---|---|",
    ]
    for name, item in table.items():
        required = ", ".join(item["required"]) or "—"
        one = " or ".join(item["one_of"]) or "—"
        text.append(f"| `{name}` | {required} | {one} | {item['status']} |")
    return "\n".join(text) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="replace the two evidence files")
    args = parser.parse_args()
    table = collect()
    for name, data in [("inventory.json", json.dumps(table, indent=2, sort_keys=True) + "\n"),
                       ("inventory.md", render(table))]:
        target = HERE / name
        if args.write:
            target.write_text(data)
        elif target.read_text() != data:
            raise SystemExit(f"Installed decoder inventory differs in {name}")
    print(render(table).splitlines()[2])


if __name__ == "__main__":
    main()
