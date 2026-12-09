#!/usr/bin/env python3
"""Diagnose one cell's diffusion connectivity, without running or changing DRC.

This reads three small, pinned upstream source files and the public standard
cell GDS. It models all four active/contact aliases plus Metal1 in the deck.
A short in this subset is sufficient evidence of a short in the full graph.
The gate-cut comparison is a diagnostic counterfactual, not a signoff fix.
Requires gdstk; all geometry stays within the selected cell.
"""

import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
import urllib.request

import gdstk


PDK_REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"
PDK_ROOT_URL = "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/"
PUBLIC_GDS_URL = (PDK_ROOT_URL + PDK_REVISION +
                  "/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds")
PUBLIC_GDS_SHA256 = "54fd3679e868e1e5ac73fc738a5797b76b1b5739c201f8d73f9a25be30f4c94a"
SOURCE_PATHS = {
    "deck": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc",
    "layers": "ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/layers_def.drc",
    "well_rules": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/feol/5_1_nwell.drc",
}
SOURCE_SHA256 = {
    "deck": "12b03e309986ed7f079ca9283eb29d6635918f53ddd09c3c82ea232cca739567",
    "layers": "a71a4f6250b0220a5608c6d6cc6ef7a9b0a4a8f3f2820208216630528e163147",
    "well_rules": "364585d9855663b23e02b3ad99352fe8a2866d6683897d5a8abb38d1a6b84914",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_sources():
    result = {}
    texts = {}
    for name, path in SOURCE_PATHS.items():
        url = PDK_ROOT_URL + PDK_REVISION + "/" + path
        with urllib.request.urlopen(url, timeout=30) as response:
            data = response.read()
        if digest(data) != SOURCE_SHA256[name]:
            raise ValueError("Pinned source SHA-256 mismatch: " + name)
        texts[name] = data.decode("utf-8")
        result[name] = {"url": url, "sha256": digest(data)}
    required = {
        "deck": [
            "nactiv  = activ_drw.not(psd_drw.join(nsd_block))",
            "pactiv  = activ_drw.and(psd_drw)",
            "pact_fet = pactiv.and(nwell_drw)",
            "nact_fet = nactiv.and(pwell)",
            "pwell_allowed = CHIP.not(pwell_block)",
            "pwell = pwell_allowed.not(nwell_drw).not(digisub_gap)",
            "connect(cont_drw, nactiv)", "connect(cont_drw, pactiv)",
            "connect(nact_fet, cont_drw)", "connect(pact_fet, cont_drw)",
            "connect(cont_drw, metal1_con)",
            "metal1_con    = metal1_drw.not(metal1_res)",
            "nwell_nets = nwell_drw.nets",
        ],
        "layers": [
            "activ_drw = get_polygons(1, 0)",
            "gatpoly_drw = get_polygons(5, 0)",
            "cont_drw = get_polygons(6, 0)",
            "nsd_block = get_polygons(7, 21)",
            "psd_drw = get_polygons(14, 0)",
            "metal1_drw = get_polygons(8, 0)",
            "metal1_res = get_polygons(8, 29)",
            "nwell_drw = get_polygons(31, 0)",
            "pwell_block = get_polygons(46, 21)",
            "digisub_drw = get_polygons(60, 0)",
        ],
        "well_rules": [
            "nwell_nets.space(nw_b_value.um, props_eq)",
            "nwell_nets.space(nw_b1_value.um, props_ne)",
        ],
    }
    for name, expressions in required.items():
        for expression in expressions:
            if expression not in texts[name]:
                raise ValueError("Pinned source expression not found: " + expression)
        result[name]["verified_expressions"] = expressions
    return result


def boolean(left, right, operation):
    return gdstk.boolean(left, right, operation, precision=0.000001)


def connected_labels(metal, contacts, diffusions, labels):
    """Independent polygon-intersection graph for the three conductor classes."""
    nodes = metal + contacts + diffusions
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    metal_end = len(metal)
    contact_end = metal_end + len(contacts)
    for i in range(metal_end, contact_end):
        for j in list(range(metal_end)) + list(range(contact_end, len(nodes))):
            # This cell's relevant overlaps have positive area. No edge-only
            # connectivity is needed to establish the reported shorts.
            if boolean([nodes[i]], [nodes[j]], "and"):
                parent[find(i)] = find(j)
    groups = {}
    for label in labels:
        for i, polygon in enumerate(metal):
            if gdstk.inside([label.origin], [polygon])[0]:
                groups.setdefault(find(i), set()).add(label.text)
    return sorted(sorted(names) for names in groups.values())


def diagnose(gds_path, cell_name):
    sources = verify_sources()
    gds_bytes = gds_path.read_bytes()
    if digest(gds_bytes) != PUBLIC_GDS_SHA256:
        raise ValueError("Input must be the exact pinned public standard-cell GDS: " + PUBLIC_GDS_URL)
    library = gdstk.read_gds(gds_path)
    if not math.isclose(library.unit, 1e-6, rel_tol=1e-12, abs_tol=0):
        raise ValueError("Expected GDS user unit 1e-6 meters")
    if not math.isclose(library.precision, 1e-9, rel_tol=1e-12, abs_tol=0):
        raise ValueError("Expected GDS database precision 1e-9 meters")
    cell = next(c for c in library.cells if c.name == cell_name)
    polygons = cell.get_polygons()
    labels = [label for label in cell.get_labels() if label.layer == 8]

    def layer(number, datatype=0):
        return [p for p in polygons if p.layer == number and p.datatype == datatype]

    cell_data = {
        "polygons": sorted((p.layer, p.datatype, p.points.tolist()) for p in polygons),
        "labels": sorted((x.text, list(x.origin), x.layer, x.texttype) for x in cell.get_labels()),
    }
    metal = boolean(layer(8), layer(8, 29), "not")
    contacts = boolean(layer(6), [], "or")
    nactive = boolean(layer(1), layer(14) + layer(7, 21), "not")
    pactive = boolean(layer(1), layer(14), "and")
    # This specialization is exact for the normal inverter: no pwell block or
    # digisub boundary is present. It is deliberately not a special-device model.
    if layer(46, 21) or layer(60):
        raise ValueError("This bounded witness requires no pwell_block or digisub")
    extent = gdstk.rectangle(*cell.bounding_box())
    pwell = boolean([extent], layer(31), "not")
    aliases = {
        "nactiv": nactive, "pactiv": pactive,
        "nact_fet": boolean(nactive, pwell, "and"),
        "pact_fet": boolean(pactive, layer(31), "and"),
    }
    groups = {}
    for mode, cut_names in [("none", ()), ("first_two", ("nactiv", "pactiv")),
                            ("all_four", tuple(aliases))]:
        regions = []
        for name, alias in aliases.items():
            regions.extend(boolean(alias, layer(5), "not") if name in cut_names else alias)
        groups[mode] = connected_labels(metal, contacts, regions, labels)
    uncut, partial, cut = groups["none"], groups["first_two"], groups["all_four"]
    per_type = {}
    for name, regions in [("nactive", nactive), ("pactive", pactive)]:
        per_type[name] = {
            "uncut": connected_labels(metal, contacts, regions, labels),
            "gate_cut": connected_labels(metal, contacts, boolean(regions, layer(5), "not"), labels),
        }
    if uncut != [["A"], ["VDD", "VSS", "Y"]]:
        raise AssertionError("Expected inverter short not reproduced: " + repr(uncut))
    if partial != uncut:
        raise AssertionError("Expected uncut-alias bypass not reproduced: " + repr(partial))
    if cut != [["A"], ["VDD"], ["VSS"], ["Y"]]:
        raise AssertionError("Counterfactual separation not reproduced: " + repr(cut))
    return {
        "python": platform.python_version(), "gdstk": gdstk.__version__,
        "pdk_revision": PDK_REVISION, "sources": sources,
        "public_gds_url": PUBLIC_GDS_URL,
        "gds": str(gds_path), "gds_sha256": digest(gds_bytes),
        "gds_unit_m": library.unit, "gds_precision_m": library.precision,
        "cell": cell_name,
        "flattened_cell_geometry_sha256": digest(json.dumps(cell_data, sort_keys=True).encode()),
        "boolean_precision_um": 0.000001,
        "label_groups_uncut": uncut, "label_groups_gate_cut": cut,
        "label_groups_by_cut": groups,
        "active_contact_aliases": list(aliases),
        "per_diffusion_type": per_type,
        "scope": "public inverter; four active/contact aliases and Metal1; no full DRC or runtime cause proof",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gds", type=Path)
    parser.add_argument("--cell", default="sg13cmos5l_inv_1")
    args = parser.parse_args()
    print(json.dumps(diagnose(args.gds, args.cell), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
