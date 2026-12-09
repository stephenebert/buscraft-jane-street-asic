#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Extract review frames from the released final-gate HX711 recordings."""

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path


WINDOW_PS = (-3_000_000, 9_000_000)
PS_PER_US = 1_000_000


def read_csv(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def signal(rows, key):
    changes = []
    for row in rows:
        level = int(row[key])
        if not changes or level != changes[-1][1]:
            changes.append((int(row["time_ps"]), level))
    return changes


def clip(transitions, origin, capture_end):
    """Return a step trace beginning and ending inside the recorded window."""
    start, end = (origin + offset for offset in WINDOW_PS)
    if start < transitions[0][0] or end > capture_end:
        raise ValueError("Replay window falls outside the recorded capture")
    initial = next(level for time, level in reversed(transitions) if time <= start)
    middle = [(time, level) for time, level in transitions if start < time < end]
    final = next(level for time, level in reversed(transitions) if time <= end)
    return [((time - origin) / PS_PER_US, level)
            for time, level in [(start, initial), *middle, (end, final)]]


def frames_for_run(folder, recorded, alarm_case):
    console = (folder/'console.log').read_text()
    console_reads = [(channel, int(status), int(value)) for channel, status, value in
                     re.findall(r"^HX711_READ ([ab]) (\d+) (\d+)\r?$", console, re.M)]
    expected_reads = [(app["channel"], 0, app["retval"]) for app in recorded["applications"]]
    if not recorded["execution_pass"] or console_reads != expected_reads:
        raise ValueError(f"Recorded audit and Linux reads disagree for {folder.name}")

    pins = read_csv(folder/"pins.csv")
    alarms = read_csv(folder/"alarm.csv")
    if any(int(row["alarm"]) != ((int(row["pins"], 16) >> 4) & 1) for row in alarms):
        raise ValueError("Captured alarm disagrees with UIO4")
    end = int(read_csv(folder/"gpio.csv")[-1]["time_ps"])
    signals = {"clock": signal(pins, "sck"), "dout": signal(pins, "dout"),
               "alarm": signal(alarms, "alarm")}
    rises = [time for time, level in signals["clock"] if level == 1]
    alarm_edges = signals["alarm"][1:]
    alarm_intervals = list(zip(alarm_edges[::2], alarm_edges[1::2]))
    frames = []
    for read_index, app in enumerate(recorded["applications"], 1):
        for index, frame in enumerate(app["wire_frames"]):
            first, last = frame["first_rise_ps"], frame["last_rise_ps"]
            frame_rises = [time for time in rises if first <= time <= last]
            if len(frame_rises) != frame["pulse_count"] or frame_rises[0] != first or frame_rises[-1] != last:
                raise ValueError("Audited frame boundaries disagree with pin capture")
            origin = frame_rises[23]
            delivered = index == len(app["wire_frames"]) - 1
            alarm_us = [((up - origin) / PS_PER_US, (down - origin) / PS_PER_US)
                        for (up, _), (down, _) in alarm_intervals if first <= up <= last]
            frames.append({
                "frame": len(frames) + 1,
                "channel": frame["source_channel"].upper(),
                "next_channel": {25: "A", 26: "B"}[frame["pulse_count"]],
                "linux_read": read_index if delivered else None,
                "linux_value": app["retval"] if delivered else None,
                "wire_hex": frame["wire_hex"].upper(),
                "alarm_us": alarm_us,
                **{name: clip(edges, origin, end) for name, edges in signals.items()},
            })

    if (len(frames) != 7 or sum(bool(frame["alarm_us"]) for frame in frames) != len(alarm_intervals)
            or [frame["frame"] for frame in frames if frame["alarm_us"]]
            != alarm_case["alarmed_wire_frames"]):
        raise ValueError(f"Timeline and independently audited alarm frames disagree for {folder.name}")
    return frames


NET = '40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decode(folder, profile, short):
    """Recover words from DOUT after each falling SCK edge, before the next pulse."""
    from bisect import bisect_right
    pins = read_csv(folder/'pins.csv')
    gpio = read_csv(folder/'gpio.csv')
    alarms = read_csv(folder/'alarm.csv')
    times = [int(r['time_ps']) for r in pins]
    if times != sorted(set(times)) or any(int(r['pins'], 16) != int(r['dout']) << 1
                                         or r['oe'] != '02' for r in pins):
        raise ValueError("Invalid pin record")
    if any(r['oe'] != '12' for r in alarms) or alarms[0]['alarm'] != '0' or alarms[-1]['alarm'] != '0':
        raise ValueError("Incorrect alarm drive")
    for i, row in enumerate(gpio, 1):
        t = int(row['time_ps'])
        sample = pins[bisect_right(times, t) - 1]
        if (int(row['seq']) != i or t < times[0] or row['dout'] != sample['dout']
                or row['sck'] != sample['sck']
                or row['reply'] != (sample['dout'] if row['request'] == 'G' else 'K')):
            raise ValueError(f"GPIO sample {i} disagrees with pins")
    if ''.join(r['request'] for r in gpio if r['request'] in ('a','b')) != 'aabba':
        raise ValueError("Unexpected requested channels")
    edges = signal(pins, 'sck')
    if edges[0][1] or edges[-1][1] or len(edges) != 357:
        raise ValueError("Unexpected SCK edge count")
    samples = [gpio[i+2] for i, r in enumerate(gpio) if r['request'] == 'H']
    if len(samples) != 178:
        raise ValueError("Missing GPIO pulse")
    groups = []
    for i, ((rise, _), (fall, _)) in enumerate(zip(edges[1::2], edges[2::2])):
        if fall-rise != 2_500_000 or samples[i]['request'] != 'G' or int(samples[i]['time_ps']) != fall + 2_499_999:
            raise ValueError("Incorrect SCK timing or sampling")
        if not groups or rise - groups[-1][-1][0] > 5_000_000:
            groups.append([])
        elif rise - groups[-1][-1][0] != 5_000_000:
            raise ValueError("Short SCK period")
        groups[-1].append((rise, samples[i]['reply']))
    if list(map(len, groups)) != [25,25,26,26,26,25,25]:
        raise ValueError("Unexpected channel-selection pulses")
    channel = 'a'
    frames = []
    expected_faults = {'nominal': [], 'stale': [4,5,6], 'one-shot': [4]}[profile]
    for i, group in enumerate(groups, 1):
        word = int(''.join(bit for _,bit in group[:24]), 2)
        target = 0xe1c387 if channel == 'b' and i not in expected_faults else 0x123456
        if word != target:
            raise ValueError(f"Unexpected wire word on conversion {i}")
        frames.append(dict(first_rise_ps=group[0][0], last_rise_ps=group[-1][0],
                           source_channel=channel, pulse_count=len(group), wire_hex=f'{word:06X}'))
        channel = {25:'a', 26:'b'}[len(group)]
    applications = []
    start = 0
    for channel, stop in zip('aabba', (1, 2, 4, 5, 7)):
        if frames[stop-1]['source_channel'] != channel:
            raise ValueError("Linux read selected the wrong channel")
        code = int(frames[stop - 1]['wire_hex'], 16) ^ 0x800000
        applications.append(dict(channel=channel, retval=code, wire_frames=frames[start:stop]))
        start = stop
    observation = dict(execution_pass=True, applications=applications)
    result = frames_for_run(folder, observation, dict(alarmed_wire_frames=expected_faults))
    widths = [round((b-a)*PS_PER_US) for r in result for a,b in r['alarm_us']]
    if widths != [4_860_000] * len(expected_faults):
        raise ValueError("Alarm pulse count or duration changed")
    console = (folder/'console.log').read_text()
    if not all(s in console for s in ('IIO_NAME=hx711','TRANSPORT_ERRORS=0','HX711_END')):
        raise ValueError("Guest run incomplete")
    cfg = json.loads((folder/'run.json').read_text())
    if (cfg['clock_ns'] != 20 or cfg['gate_sources_sha256']['netlist.v'] != NET or
            cfg['delay_annotation'] or cfg['fast_conversion'] != short or cfg['profile'] != profile
            or cfg['firmware_sha256'] != digest(folder/'firmware.hex')
            or cfg['monitor_sha256'] != digest(folder/'monitor.hex')):
        raise ValueError("Wrong HX711 implementation")
    return result


def extract(path):
    """Decode the two full-length captures and three shortened-conversion controls."""
    base = path / 'hx711'
    receipt = json.loads((base/'replay-receipt.json').read_text())
    if not receipt['passed'] or receipt['netlist_sha256'] != NET:
        raise ValueError("The replay comes from a different circuit")
    result = {}
    for length, profiles in [('full', ('nominal', 'stale')), ('short', ('nominal', 'stale', 'one-shot'))]:
        for profile in profiles:
            folder = base / f'gates-{length}-{profile}'
            records = decode(folder, profile, length == 'short')
            case = receipt['results'][folder.name]
            observed = json.loads((folder / 'verified.json').read_text())
            if (not observed['passed'] or observed['netlist'] != NET
                    or case['sha256'] != digest(folder/'verified.json')
                    or case['codes'] != [r['linux_value'] for r in records if r['linux_read']]
                    or case['alarmed_wire_frames'] != [r['frame'] for r in records if r['alarm_us']]
                    or any(digest(folder/k) != v for k,v in observed['hashes'].items())):
                raise ValueError('Capture receipt mismatch')
            if length == 'full':
                result[profile] = records
    return dict(receipt_sha256=digest(base/'replay-receipt.json'), netlist_sha256=NET,
                clock_hz=50_000_000, artifact_run=receipt['artifact_run'],
                window_us=[offset / PS_PER_US for offset in WINDOW_PS], runs=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Extracted Build 7 quick-review directory")
    parser.add_argument("output", type=Path, help="Output replay JSON")
    args = parser.parse_args()
    args.output.write_text(json.dumps(extract(args.archive), indent=2) + "\n")
