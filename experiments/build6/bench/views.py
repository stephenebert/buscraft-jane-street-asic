# SPDX-License-Identifier: Apache-2.0
"""Build propagation-only Icarus views. Original files remain read-only."""
from hashlib import sha256
from pathlib import Path
import re
from .sram import scalar_model, scalar_netlist, sdf_outputs, propagation_only_macro_checks

MACRO = "RM_IHPSG13_1P_512x16_c2_bm_bist"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def only(folder, pattern):
    result, = folder.glob(pattern)
    return result


def alias(text, names, sdf):
    # Escaped periods in flat instance names confuse the SDF reader. Check
    # the inverse byte for byte before scalarizing the memory outputs.
    table = {}
    for i, name in enumerate(names):
        key = re.escape(name) if sdf else chr(92)+name+" "
        table[key] = f"quad_instance_{i:04d}_alias" + ("" if sdf else " ")
    backward = {v:k for k,v in table.items()}
    seen = set()

    def change(m):
        seen.add(m[0])
        return table[m[0]]

    pattern = "|".join(map(re.escape, table))
    adapted = re.sub(pattern, change, text)
    assert seen == set(table) and len(table) == len(names)
    assert re.sub(r"quad_instance_\d{4}_alias"+("" if sdf else " "),
                  lambda m: backward[m[0]], adapted) == text
    return adapted


def prepare(final, libs, directory):
    final, libs = Path(final), Path(libs)
    stdcell = libs / "sg13cmos5l_stdcell/verilog"
    sram = libs / "sg13cmos5l_sram/verilog"
    model = sram / (MACRO + ".v")
    logic = only(final/"nl", "*.nl.v")
    text = logic.read_text()
    assert "module tt_um_stephen_ebert_flex6 " in text or "module tt_um_stephen_ebert_flex6(" in text
    assert text.count(MACRO+" ") == 5
    names = re.findall(r"^\s*(?:sg13cmos5l_tielo|sg13cmos5l_tiehi|"+MACRO+r")\s+\\([^\s]+)\s*\(", text, re.M)
    names.sort(key=lambda x: (-len(x), x))
    assert len(set(names)) == len(names) and "shared_memory.dmem" in names
    net, memory = directory/"gates.v", directory/"sram.v"
    net.write_text(scalar_netlist(alias(text, names, False)))
    memory.write_text(scalar_model(model.read_text()))
    sources = [sram/"RM_IHPSG13_1P_core_behavioral_bm_bist.v", memory,
               stdcell/"sg13cmos5l_udp.v", stdcell/"sg13cmos5l_stdcell.v", net]
    inputs = {p.name: digest(p) for p in [logic, model, *sources]}
    views = {}
    for path in sorted((final/"sdf").glob("*/*.sdf")):
        corner = path.parent.name
        raw = path.read_text()
        adapted, removed = propagation_only_macro_checks(sdf_outputs(alias(raw, names, True)))
        counts = {s: raw.count("("+s+" ") for s in ("INTERCONNECT", "IOPATH")}
        assert all(n > 0 and adapted.count("("+s+" ") == n for s,n in counts.items())
        assert len(removed) == 5 and raw.count("(TIMINGCHECK") == adapted.count("(TIMINGCHECK")+5
        target = directory/(corner+".sdf")
        target.write_text(adapted)
        views[corner] = dict(original=digest(path), adapted=digest(target), arcs=counts,
                             omitted_macro_checks=removed, skipped_sections=adapted.count("(TIMINGCHECK"))
    assert len(views) == 3 and {k.split("_")[1] for k in views} == {"fast", "typ", "slow"}
    return sources, inputs, views
