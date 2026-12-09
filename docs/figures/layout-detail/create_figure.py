#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render selected, hash-checked GDS layers; never reconstruct a layout."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REGION = [610.0, 330.0, 670.0, 366.0]
COLORS = {'Metal1': '#31677f', 'Metal2': '#c08c4c', 'Via1': '#233340'}
LAYERS = {'Metal1': [8, 0], 'Via1': [19, 0], 'Metal2': [10, 0], 'Metal4': [50, 0]}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def intersects(bbox, area):
    return bbox is not None and bbox[1][0] >= area[0] and bbox[0][0] <= area[2] \
        and bbox[1][1] >= area[1] and bbox[0][1] <= area[3]


def extract(args):
    import gdstk
    qualification = json.loads((ROOT / 'results/pin_routing_evidence/physical_qualification.json').read_text())
    gds = args.gds or Path(qualification['exports']['gds']['path'])
    lef_key = next(k for k in qualification['evidence'] if k.endswith('/lef/sg13cmos5l_stdcell.lef'))
    map_key = next(k for k in qualification['evidence'] if k.endswith('/tech/sg13cmos5l.map'))
    lef, mapping = args.cell_lef or Path(lef_key), args.layer_map or Path(map_key)
    expected = {'gds': qualification['exports']['gds']['sha256'],
                'cell_lef': qualification['evidence'][lef_key]['sha256'],
                'layer_map': qualification['evidence'][map_key]['sha256']}
    for key, path in [('gds', gds), ('cell_lef', lef), ('layer_map', mapping)]:
        if sha(path) != expected[key]:
            raise SystemExit('Qualified source mismatch: ' + key)
    map_text = mapping.read_text()
    for name, (layer, datatype) in LAYERS.items():
        if not re.search(r'^' + name + r'\s+\S+\s+' + str(layer) + r'\s+' + str(datatype) + r'\s*$', map_text, re.M):
            raise SystemExit('Layer mapping mismatch: ' + name)
    sizes = {}
    for macro in re.split(r'\nMACRO ', lef.read_text())[1:]:
        name = macro.split()[0]
        match = re.search(r'\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;', macro)
        origin = re.search(r'\bORIGIN\s+([\d.]+)\s+([\d.]+)\s*;', macro)
        if match and origin and tuple(map(float, origin.groups())) == (0.0, 0.0):
            sizes[name] = tuple(map(float, match.groups()))
    lib = gdstk.read_gds(str(gds))
    if lib.unit != 1e-6 or lib.precision != 1e-9:
        raise SystemExit('Unexpected GDS units')
    top = lib.top_level()[0]
    if top.name != 'tt_um_stephen_ebert_flex' or top.bounding_box() != ((0.0, 0.0), (1289.28, 710.64)):
        raise SystemExit('Unexpected top or outline')
    detail = {name: [] for name in ('Metal1', 'Metal2', 'Via1')}
    for name in detail:
        layer, datatype = LAYERS[name]
        # GDS routing uses both BOUNDARY polygons and PATH records.
        # depth=0 avoids duplicating the referenced cells processed below.
        for poly in top.get_polygons(depth=0, include_paths=True, layer=layer, datatype=datatype):
            if intersects(poly.bounding_box(), REGION):
                detail[name].append(poly)
    cells = []
    references = 0
    for ref in top.references:
        if not intersects(ref.bounding_box(), REGION):
            continue
        references += 1
        for name in detail:
            layer, datatype = LAYERS[name]
            detail[name].extend(ref.get_polygons(layer=layer, datatype=datatype))
        if ref.cell_name in sizes:
            width, height = sizes[ref.cell_name]
            rectangle = gdstk.rectangle((0, 0), (width, height))
            rectangle.transform(magnification=ref.magnification, x_reflection=ref.x_reflection,
                                rotation=ref.rotation, translation=ref.origin)
            if intersects(rectangle.bounding_box(), REGION):
                cells.append(rectangle.points.tolist())
    window = gdstk.rectangle(REGION[:2], REGION[2:])
    detail = {name: [p.points.tolist() for p in gdstk.boolean(polys, window, 'and', precision=0.001)]
              for name, polys in detail.items()}
    overview = [p.points.tolist() for p in top.get_polygons(layer=50, datatype=0)]
    # Cross-check the spatially filtered extraction against the library's direct
    # full-hierarchy flattening, which includes all polygons, paths and repeats.
    checks = {}
    for name in detail:
        layer, datatype = LAYERS[name]
        flattened = top.get_polygons(include_paths=True, layer=layer, datatype=datatype)
        clipped = gdstk.boolean([p for p in flattened if intersects(p.bounding_box(), REGION)],
                               window, 'and', precision=0.001)
        difference = gdstk.boolean(clipped, [gdstk.Polygon(p) for p in detail[name]],
                                  'xor', precision=0.001)
        area = sum(p.area() for p in difference)
        checks[name] = {'flattened_polygons': len(flattened), 'difference_area_um2': area,
                        'clipped_area_um2': sum(p.area() for p in clipped)}
        if difference:
            raise SystemExit('Extraction differs from direct flattened layer: ' + name)
    data = dict(schema='qualified-layout-detail-v1', sources_sha256=expected,
                qualification_sha256=sha(ROOT / 'results/pin_routing_evidence/physical_qualification.json'),
                design=top.name, units='micrometres', gds_grid_um=0.001,
                die=[0, 0, 1289.28, 710.64], region=REGION, layers=LAYERS,
                polygons=detail, cell_placement_boxes=cells, overview_metal4=overview,
                intersecting_gds_references=references,
                direct_flattening_check=checks, gdstk_version=gdstk.__version__,
                extraction='GDS polygons and PATH geometry, including hierarchy transforms, clipped to region; layer-wise union, 0.001 um grid. Cell placement boxes use qualified LEF sizes and GDS reference transforms.',
                limits='Selected layers only; no net ownership, engine boundaries, signal/power classification or new physical checks inferred.')
    payload = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    (HERE / 'geometry.json.gz').write_bytes(gzip.compress(payload, mtime=0))
    return data


def render(data):
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 18,
                         'svg.fonttype': 'none', 'svg.hashsalt': 'qualified-layout-detail-v1',
                         'axes.linewidth': 0.8})
    fig = plt.figure(figsize=(14, 6.4), facecolor='white')
    dark = '#263640'
    overview = fig.add_axes([0.035, 0.35, 0.31, 0.39])
    overview.add_collection(PolyCollection(data['overview_metal4'], facecolor='#c3cbd0', edgecolor='none'))
    outline = data['die']
    overview.add_patch(Rectangle((0, 0), outline[2], outline[3], fill=False, edgecolor=dark, linewidth=1.2))
    x0, y0, x1, y1 = data['region']
    overview.add_patch(Rectangle((x0, y0), x1-x0, y1-y0, fill=False, edgecolor='#af552c', linewidth=2.0))
    overview.annotate('detail', xy=(x1, y1), xytext=(950, 550), fontsize=17, color='#8f4321',
                      arrowprops=dict(arrowstyle='-', color='#af552c', linewidth=1.2))
    overview.set(xlim=(-8, outline[2]+8), ylim=(-8, outline[3]+8), aspect='equal')
    overview.axis('off')
    fig.text(0.035, 0.885, 'The full block', fontsize=21, color=dark, weight='bold')
    fig.text(0.035, 0.82, 'Metal4 · outline to scale', fontsize=17, color='#566771')
    fig.text(0.035, 0.28, '1,289.28 × 710.64 µm', fontsize=18, color=dark)
    fig.text(0.035, 0.22, '6 × 4 Tiny Tapeout tiles', fontsize=17, color='#566771')

    ax = fig.add_axes([0.39, 0.235, 0.585, 0.64])
    ax.set_facecolor('#fafbf9')
    ax.add_collection(PolyCollection(data['cell_placement_boxes'], facecolor='none', edgecolor='#aeb9bd', linewidth=0.55))
    for name in ('Metal1', 'Metal2', 'Via1'):
        ax.add_collection(PolyCollection(data['polygons'][name], facecolor=COLORS[name], edgecolor='none', alpha=0.90 if name == 'Metal2' else 1.0))
    ax.set(xlim=(x0,x1), ylim=(y0,y1), aspect='equal')
    ax.set_xticks([]); ax.set_yticks([])
    for spine in ax.spines.values(): spine.set_color('#809098')
    fig.text(0.39, 0.94, 'Actual cell placement and lower-metal wiring', fontsize=20, color=dark, weight='bold')
    fig.text(0.39, 0.89, 'x 610–670 µm  ·  y 330–366 µm', fontsize=17, color='#566771')
    # The scale bar length is in physical data coordinates, below the clipped image.
    ax.plot([x0, x0+10], [y0-2.0, y0-2.0], color=dark, lw=3, clip_on=False)
    ax.text(x0+5, y0-3.0, '10 µm', ha='center', va='top', fontsize=17, color=dark, clip_on=False)
    handles = [Line2D([0],[0], color=COLORS[n], linewidth=7, label=n) for n in ('Metal1','Via1','Metal2')]
    handles.append(Line2D([0],[0], color='#aeb9bd', linewidth=1.2, label='Cell outline'))
    fig.legend(handles=handles, loc='lower center', bbox_to_anchor=(0.63,0.012),
               ncol=4, frameon=False, fontsize=16, handlelength=1, columnspacing=1.25)
    for ext in ('png', 'svg'):
        metadata = {'Creator': 'Qualified GDS layer render'}
        if ext == 'svg':
            metadata['Date'] = None
        fig.savefig(HERE / ('qualified-layout-detail.'+ext), dpi=150, metadata=metadata)
    plt.close(fig)
    record = {key: value for key,value in data.items() if key not in ('polygons','cell_placement_boxes','overview_metal4')}
    record.update(polygon_counts={n:len(p) for n,p in data['polygons'].items()},
                  cell_outline_count=len(data['cell_placement_boxes']),
                  geometry_sha256=sha(HERE/'geometry.json.gz'),
                  figure_sha256={ext:sha(HERE/('qualified-layout-detail.'+ext)) for ext in ('png','svg')},
                  caption='Qualified Buscraft layout, 1,289.28 × 710.64 µm. Left: the full outline and Metal4, with the magnified region marked. Right: actual Metal1, Via1 and Metal2 geometry with placed-cell outlines from the qualified GDS and LEF. Other layers are omitted for legibility. This is a rendering of the retained layout, not a chip photograph or a new physical check.')
    (HERE/'provenance.json').write_text(json.dumps(record, indent=2, sort_keys=True)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extract', action='store_true', help='Re-extract from hash-checked qualified source files')
    parser.add_argument('--gds', type=Path)
    parser.add_argument('--cell-lef', type=Path)
    parser.add_argument('--layer-map', type=Path)
    args = parser.parse_args()
    data = extract(args) if args.extract else json.loads(gzip.decompress((HERE/'geometry.json.gz').read_bytes()))
    render(data)


if __name__ == '__main__':
    main()
