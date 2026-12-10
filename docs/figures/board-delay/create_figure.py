#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Plot recorded delayed digital edges; do not synthesize an analog waveform."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.flex_board_envelope.audit_v2 import audit_case, read


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create(run, output):
    folder = run / 'nominal-routed/e0-short_then_target-p0'
    reference = folder.with_name(folder.name + '-alone')
    plan = read(run / 'source/experiments/flex_board_envelope/plan.json')
    spec = next(item for item in read(run / 'stimuli.json')
                if item['id'] == 'short_then_target-p0')
    programs = read(run / 'programs.json')
    result, rows = audit_case(folder, spec, plan['profiles'][0], plan, programs)
    alone, _ = audit_case(reference, spec, plan['profiles'][0], plan, programs)
    assert result['electrical_passed'] and result['functional_passed']
    assert result['uart_edges'] == alone['uart_edges']
    assert result['uart_epochs'] == alone['uart_epochs']
    meta = read(folder / 'observed.json')
    event = result['event']
    origin = meta['bus_epoch_ps'] + event['core_output_ps']
    low = (event['window_ps'][0] - event['core_output_ps']) / 1e6
    high = (event['window_ps'][1] - event['core_output_ps']) / 1e6
    first, last = -15, 15
    before = [row for row in rows if row['t_ps'] < origin + first * 1e6][-1]
    selected = [before] + [row for row in rows
                          if origin + first * 1e6 <= row['t_ps'] <= origin + last * 1e6]
    tail = dict(selected[-1], t_ps=int(origin + last * 1e6))
    selected.append(tail)
    channels = [
        ('Controller SCL', lambda r: r['drive'] >> 1 & 1, '#737b85'),
        ('SCL seen by chip', lambda r: r['scl_asic'], '#007c83'),
        ('SCL seen by MCP', lambda r: r['scl_mcp'], '#263e60'),
        ('Chip event (UIO5)', lambda r: r['event'], '#aa5124'),
        ('Projected GPIO recognition', lambda r: r['gpio_recognized'], '#aa5124'),
        ('Peer UART (UIO1)', lambda r: r['uio_out'] >> 1 & 1, '#263e60'),
    ]
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10,
                         'axes.labelcolor': '#263240', 'text.color': '#263240'})
    fig, axes = plt.subplots(6, 1, figsize=(10.8, 6.8), sharex=True)
    fig.subplots_adjust(left=.27, right=.96, top=.83, bottom=.255, hspace=.32)
    times = [(row['t_ps'] - origin) / 1e6 for row in selected]
    data = []
    for ax, (label, sample, color) in zip(axes, channels):
        values = [sample(row) for row in selected]
        ax.axvspan(low, high, color='#e2efed', linewidth=0)
        ax.axvline(0, color='#aa5124', linewidth=.8, linestyle=':')
        ax.step(times, values, where='post', color=color, linewidth=1.5)
        ax.set_ylim(-.2, 1.2)
        ax.set_xlim(first, last)
        ax.set_yticks([])
        ax.set_ylabel(label, rotation=0, ha='right', va='center', labelpad=14)
        for side in ('left', 'right', 'top'):
            ax.spines[side].set_visible(False)
        ax.spines['bottom'].set_color('#d4d9dd')
        ax.tick_params(axis='x', length=3, color='#9ba4ac')
        data.append({'signal': label, 'time_us': times, 'values': values})
    axes[-1].set_xlabel('Time relative to the observed chip event (µs)', labelpad=9)
    fig.text(.04, .945, 'The event still lands inside the selected byte',
             fontsize=17, weight='bold')
    fig.text(.04, .9, 'Routed Buscraft simulation, 100 pF and 4.7 kΩ. Short read followed by a complete read.',
             fontsize=10.5)
    fig.text(.04, .11,
             'Shading: the selected MCP clock-bit window. GPIO recognition is projected 0.5 µs after the event.\n'
             'UART matches its isolated reference over the entire run (17 complete frames).', fontsize=10)
    fig.text(.04, .045,
             'Assumed receiver thresholds and delays; functional cells without SDF. No analog or hardware measurement.',
             fontsize=9, color='#5e6771')
    output.mkdir(parents=True, exist_ok=True)
    fig.savefig(output / 'delayed-edges.png', dpi=180, facecolor='white')
    svg = output / 'delayed-edges.svg'
    fig.savefig(svg, facecolor='white')
    svg.write_text('\n'.join(line.rstrip() for line in svg.read_text().splitlines()) + '\n')
    plt.close(fig)
    record = dict(case=folder.name, profile=plan['profiles'][0],
                  trace_sha256=digest(folder / 'trace.csv'),
                  reference_trace_sha256=digest(reference / 'trace.csv'),
                  observed_sha256=digest(folder / 'observed.json'),
                  plan_sha256=digest(run / 'source/experiments/flex_board_envelope/plan.json'),
                  generator_sha256=digest(Path(__file__)),
                  event=event, uart_complete_frames=len(result['uart']['frames']),
                  window_relative_us=[low, high], channels=data,
                  scope='Recorded digital simulation plus declared GPIO delay projection; not analog or silicon measurement.')
    (output / 'figure-data.json').write_text(json.dumps(record, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    create(args.run.resolve(), args.output.resolve())
