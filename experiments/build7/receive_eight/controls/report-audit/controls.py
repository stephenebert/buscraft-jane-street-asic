"""Reproduce public fixture controls using an independent waveform specification."""
import argparse
import csv
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
import sys

ROLES = ("am230x", "dcf77", "ir_rc6")
IMAGE = "sha256:f9a63ea706ae7e3993d733a1b2642e48b3371cbe80f1da82596a267955a5f496"


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def waveform(role, byte, invalid, *, closing=True):
    """Return all pad-0 edges relative to the first protocol edge, in ns."""
    spans = []
    if role == "am230x":
        spans.extend([(0, 15000), (1, 375)])
        if not invalid:
            spans.extend([(0, 1000), (1, 1000)])
            fields = (1, byte, 0, 225)
            for value in (*fields, sum(fields) % 256):
                for b in format(value, "08b"):
                    spans.extend([(0, 625), (1, 875 if b == "1" else 350)])
            spans.extend([(0, 625), (1, 50)])
    elif role == "ir_rc6":
        spans.extend([(0, 6666), (1, 2222)])
        if not invalid:
            bitstring = "10000" + format(0x12, "08b") + format(byte, "08b")
            for i, bit in enumerate(bitstring):
                high = int(bit)
                half = 2222 if i == 4 else 1111
                spans.extend([(1-high, half), (high, half)])
            spans.append((1,50))
    elif role == "dcf77":
        def bcd(value, width):
            packed = value // 10 * 16 + value % 10
            return [(packed >> i) & 1 for i in range(width)]
        def parity(fields):
            return fields + [sum(fields) % 2]
        minute = parity(bcd(byte % 60, 7))
        if invalid:
            minute[-1] ^= 1
        b = [0] * 18 + [1,0,1] + minute + parity(bcd(14, 6))
        b += parity(bcd(6,6) + bcd(7,3) + bcd(12,5) + bcd(26,8))
        spans.extend([(1,50),(0,950)])
        for bit in b:
            high = (bit + 1) * 50
            spans.extend([(1, high), (0, 500 - high)])
        if closing:
            spans.extend([(0,500),(1,50),(0,1)])
    else:
        raise ValueError(role)
    clock, edges, previous = 0, [], None
    for value, duration in spans:
        if value != previous:
            edges.append((clock*20, value))
            previous = value
        clock += duration
    return edges


def relative_edges(pins):
    """The caller supplies a settled idle, followed by changes in the line level."""
    previous = pins[0][1]
    edges = []
    for ns, level in pins[1:]:
        if level != previous:
            edges.append((ns, level))
            previous = level
    check(bool(edges), "empty wire activity")
    start = edges[0][0]
    return [(ns-start, level) for ns,level in edges]


def public_archives(root, role):
    source = root / "results/build7/census"
    if role == "dcf77":
        folder = source / "clock"
        values = [34,59]
    else:
        folder = source / "tasks" / role
        values = [v["payload"] for v in json.loads((folder/"result.json").read_text())["choices"]]
    records = []
    for j, byte in enumerate(values):
        expected = waveform(role, byte, False, closing=False)
        for model in ("rtl", "gates"):
            filename = folder / str(j) / model / "pins.csv"
            with filename.open() as stream:
                rows = csv.DictReader(stream)
                # Remove old weak fixture pulls; start at the transmitter's driven idle.
                pins = [(int(r["ns"]), int(r["pads"],16)&1) for r in rows if int(r["oe"],16)&1]
            observed = relative_edges(pins)
            check(observed == expected, f"archived {role}/{model}/{j} waveform mismatch")
            records.append(dict(model=model, value=byte, edges=len(observed),
                                file=str(filename.relative_to(root)),
                                sha256=sha256(filename.read_bytes()).hexdigest()))
    return records


def ideal(points, windows):
    """Fabricated report signals used exclusively as positive/negative controls."""
    incoming = {20*t:(h,d) for t,h,d in points}
    outputs = {}
    for w in windows:
        start = w["first_ns"] + 400
        word = w["value"]
        for i,b in enumerate([0] + [(word>>j)&1 for j in range(8)] + [1]):
            outputs[start + i*1000] = (8, b*8)
        outputs[start+10000] = (0,0)
    result = []
    oe = dout = 0
    for t in sorted(incoming.keys() | outputs.keys()):
        if t in incoming:
            host, drive = incoming[t]
        if t in outputs:
            oe, dout = outputs[t]
        result.append((t, host, drive, (host & ~oe) | (dout & oe), oe, dout))
    return result


def run(root, role, params):
    mod = import_module("experiments.build7.receive_eight.profiles." + role)
    values, phase = params
    points, meta = mod.make(values, phase)
    archives = public_archives(root, role)
    audits = []
    for case in meta["cases"]:
        byte, bad = case["raw"], case["negative"]
        f = mod.frame(byte,bad)
        pins = [(20*t, value&1) for t,value,mask in f.points]
        edges = relative_edges(pins)
        check(edges == waveform(role,byte,bad), f"{role} public case {case['index']} differs")
        audits.append(dict(raw=byte, invalid=bad, edges=len(edges)))
    rows = ideal(points, meta["windows"])
    passing = mod.check(rows,meta)
    decoder = []
    for r in passing["request_checks"]:
        check(r["decoder_image"] == IMAGE, "unexpected sigrok image")
        decoder.append({k:r[k] for k in ("input_field","negative","decoded_fields","annotation_count")})
    failures = {}
    def rejected(name, trace, expected):
        try:
            mod.check(trace, expected)
        except ValueError as exc:
            failures[name] = str(exc)
            return
        raise RuntimeError(f"mutated {role} {name} passed")
    rejected("changed_expected_report",rows,mod.wrong(meta))
    rejected("dropped_reports",ideal(points,[]),meta)
    other = list(values)
    other[0] = (other[0]+1) % 256
    other_points, _ = mod.make(other,phase)
    rejected("changed_valid_incoming_value",ideal(other_points,meta["windows"]),meta)
    # Replace only the malformed peer frame with a complete valid one. Diagnostic
    # answers remain apparently correct, so the rejection has to come from input checks.
    extra = mod.frame(values[2], False)
    case = meta["cases"][2]
    start, end = case["start_ns"]//20, case["end_ns"]//20
    replacement = [p for p in points if p[0] < start]
    replacement += [(start+t,h,d) for t,h,d in extra.points]
    replacement += [p for p in points if p[0] > end]
    rejected("valid_input_in_negative_slot",ideal(replacement,meta["windows"]),meta)
    return {"role":role, "historical_captures":archives, "public_waveforms":audits,
            "external_decodes":decoder, "synthetic_reports":passing["reports"],
            "rejected_controls":failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.repo.resolve()
    manifest = Path(__file__).resolve().with_name("sealed-sources.sha256")
    for line in manifest.read_text().splitlines():
        expected, relative = line.split("  ", 1)
        check(sha256((root / relative).read_bytes()).hexdigest() == expected,
              f"file differs from sealed source: {relative}")
    sys.path.insert(0,str(root))
    from experiments.build7.receive_eight.trial import PUBLIC_SEED, parameters
    data = {"synthetic_controls":True,"hardware_runs":0,
            "fixture_seal":"7bddca48de1665d79f5253be5f449dd731087ddd",
            "external_decoder":IMAGE,"roles":[]}
    for role in ROLES:
        data["roles"].append(run(root, role, parameters(PUBLIC_SEED, role)))
    args.out.write_text(json.dumps(data,indent=2)+"\n")
    print("Passed 12 archived trace comparisons, 12 public request comparisons and 12 rejected controls.")


if __name__ == "__main__":
    main()
