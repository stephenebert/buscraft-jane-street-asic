"""Bind the final hosted candidate, delay files and PDK simulation views to source inputs."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


TOP = "tt_um_stephen_ebert_flex6"
TECH = "ihp-sg13cmos5l"
MACRO = "RM_IHPSG13_1P_512x16_c2_bm_bist"
EXPECTED_CONFIG = "e152618764d0d648454fb5502a4b09e86b8b98420a2ee035caefa7605f01094e"
TOOLS = "53ac72e47ea11d042505263ca35e0a7683d12a86"
CORNERS = {"nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C"}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(destination):
    run = Path("runs/wokwi")
    final = run / "final"
    resolved = json.loads((run / "resolved.json").read_text())
    generated = json.loads(Path("src/config_merged.json").read_text())
    canonical = json.dumps(generated, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != EXPECTED_CONFIG:
        raise ValueError("generated configuration differs from the registered route and SRAM checker settings")
    tools_commit = subprocess.check_output(["git", "-C", "tt", "rev-parse", "HEAD"], text=True).strip()
    if tools_commit != TOOLS:
        raise ValueError("support tools revision differs")
    checksums = Path("experiments/build7/qualification-inputs.sha256")
    subprocess.run(["sha256sum", "--check", checksums], check=True)
    template = Path("tt/tech") / TECH / "def/tt_block_8x4_pgvdd.def"
    if sha(template) != "64b52f2150f699edc7fb500c2f486a51eca66fd91d3efb7347200bd2cf83a2ee":
        raise ValueError("8x4 floorplan template differs")
    for field, value in (("PDK", TECH), ("DESIGN_NAME", TOP), ("CLOCK_PERIOD", 20)):
        if resolved[field] != value:
            raise ValueError(f"resolved {field} differs")

    destination.mkdir(parents=True, exist_ok=True)
    items = {}

    def include(path, member):
        output = destination / member
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, output)
        items[member] = sha(output)

    include(final / "nl" / (TOP + ".nl.v"), "final/nl/" + TOP + ".nl.v")
    step, = run.glob("*-project-bufferrepair")
    repair = json.loads(Path("experiments/build7/physical/repair.json").read_text())
    verified = json.loads((step / "verified.json").read_text())
    for key in ("input_views", "outputs"):
        if verified[key] != repair[key]:
            raise ValueError(f"Unexpected buffer repair {key}")
    if sha(final / "nl" / (TOP + ".nl.v")) != repair["route_netlist"]:
        raise ValueError("Unexpected final netlist")
    if sha(final / "def" / (TOP + ".def")) != repair["route_def"]:
        raise ValueError("Unexpected final DEF")
    include(step / "verified.json", "repair/verified.json")
    include(step / "repair.log", "repair/repair.log")
    include(final / "def" / (TOP + ".def"), "final/def/" + TOP + ".def")
    for folder in ("spef", "sdc"):
        for view in sorted((final / folder).rglob("*")):
            if view.is_file():
                include(view, view.relative_to(run).as_posix())
    include(final / "metrics.json", "final/metrics.json")
    include(run / "resolved.json", "resolved.json")
    include(Path("src/config_merged.json"), "src/config_merged.json")
    include(checksums, "qualification-inputs.sha256")
    for row in checksums.read_text().splitlines():
        _, name = row.split(maxsplit=1)
        include(Path(name), "sources/" + name)
    files = sorted((final / "sdf").glob("*/*.sdf"))
    if len(files) != 3 or {path.parent.name for path in files} != CORNERS:
        raise ValueError(f"unexpected final SDF inventory: {files}")
    for path in files:
        include(path, path.relative_to(run).as_posix())
    for ext in ("gds", "lef", "v"):
        packaged = Path("tt_submission") / (TOP + "." + ext)
        view = final / ext / packaged.name if ext != "v" else final / "nl" / (TOP + ".nl.v")
        if sha(packaged) != sha(view):
            raise ValueError(f"submission {ext} differs from final output")
        include(packaged, "tt_submission/" + packaged.name)
    include(Path("tt_submission/pdk.json"), "tt_submission/pdk.json")

    pdk = Path(resolved["PDK_ROOT"]) / TECH
    macro = resolved["MACROS"][MACRO]
    std = pdk / "libs.ref" / resolved["STD_CELL_LIBRARY"] / "verilog"
    sram = pdk / "libs.ref/sg13cmos5l_sram/verilog"
    models = [std / "sg13cmos5l_stdcell.v", std / "sg13cmos5l_udp.v",
              sram / (MACRO + ".v"), sram / "RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    for view in models:
        include(view, "models/" + view.name)
    for libs in (resolved["CELL_LIBS"], macro["lib"]):
        for paths in libs.values():
            for path in map(Path, paths):
                include(path, "lib/" + path.name)
    macro_views = {kind: {path.name: sha(path) for path in map(Path, macro[kind])}
                   for kind in ("gds", "lef", "vh")}
    receipt = {
        "source_commit": os.environ["GITHUB_SHA"], "run_id": os.environ["GITHUB_RUN_ID"],
        "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"], "tt_support_tools": tools_commit,
        "build6_parent_submission": "9dcd7aba3659d7f447cdebae76ea2f70c259e532",
        "registered_local_routed_netlist_sha256": "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a",
        "pdk_root_used_by_hardening": str(pdk), "pdk_file": json.loads(Path("tt_submission/pdk.json").read_text()),
        "macro_views": macro_views, "generated_configuration_sha256": EXPECTED_CONFIG,
        "floorplan_template_sha256": sha(template), "files": items,
    }
    (destination / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
