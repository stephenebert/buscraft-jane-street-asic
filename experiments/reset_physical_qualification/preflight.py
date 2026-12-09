"""Run inside the pinned container; compare configuration before synthesis."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import librelane
from librelane.config import Config
from librelane.flows import Flow

OUT = Path("/output")
PDK = "/work/build/physical-closure-tools/pdk"
config_path = "/input/config.json"
meta = Config.get_meta(config_path)
flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
resolved, _ = Config.load(config_path, flow.get_all_config_variables(flow), pdk_root=PDK,
                          pdk="ihp-sg13cmos5l", design_dir="/output")
old = json.loads(Path("/input/official-resolved.json").read_text())
old_root = "/home/runner/work/protocol-emulator-asic/protocol-emulator-asic"
scripts = str(Path(librelane.__file__).parent / "scripts")


def relocate(value):
    if isinstance(value, dict):
        return {key: relocate(item) for key, item in value.items()}
    if isinstance(value, list):
        return [relocate(item) for item in value]
    if isinstance(value, str):
        if value == old_root + "/src":
            return "/output"
        value = value.replace(old_root + "/src/", "/input/")
        value = value.replace(old_root + "/tt/", "/work/build/tt-support-tools/")
        value = value.replace("/home/runner/pdk", PDK)
        value = re.sub(r"/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts", scripts, value)
    return value


new = json.loads(resolved.dumps())
normalized_old = relocate(old)
changes = {key: {"before": normalized_old.get(key), "after": new.get(key)}
           for key in set(normalized_old) | set(new) if normalized_old.get(key) != new.get(key)}
# Version/metadata serialization can include runtime-only information; no design
# variables may change silently. Inspect full comparison before allowing launch.
design_changes = {key: item for key, item in changes.items() if key != "meta"}
steps = [step.id for step in flow.Steps]
report = dict(status="passed" if not design_changes else "failed", changes=changes,
              config_sha256=hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),
              steps=steps, version=subprocess.check_output(["python3", "-m", "librelane", "--version"], text=True),
              openroad=subprocess.check_output(["openroad", "-version"], text=True).strip(),
              fresh_state_required=True)
(OUT / "preflight.json").write_text(json.dumps(report, indent=2) + "\n")
(OUT / "preflight-resolved.json").write_text(json.dumps(new, indent=2) + "\n")
assert len(steps) == 80, steps
assert steps[steps.index("OpenROAD.RepairAntennas") + 1] == "OpenROAD.RepairDesignPostGRT"
assert new["CLOCK_PERIOD"] == 50 and new["GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH"] == 250
assert new["DIE_AREA"] == [0, 0, 1289.28, 710.64]
assert not design_changes, design_changes
print(json.dumps({"status": "passed", "steps": len(steps), "configuration_changes": changes}, indent=2))
