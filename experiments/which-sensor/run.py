# SPDX-License-Identifier: Apache-2.0
"""Check the saved experiments or create new captures in an empty output path."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import lzma
from pathlib import Path

from corpus import conflicts, decode, divergence, equal_temperature, first_two, hints, require, stock
from firmware import assemble
from simulate import FREEZE, HERE, build, run


def suite(cases, control, model):
    base, alt = assemble(cases), assemble(control)
    trials = {}
    for name, options in hints(cases).items():
        trials[name] = base, options[0], cases[name]
        if len(options) == 2:
            if model == "rtl":
                trials["alt-" + name] = base, 1, cases[name]
        else:
            h = options[0]
            trials["cross-" + name] = base, 1 - h, first_two(cases[name])
            trials["32-" + name] = alt, h, first_two(control[name])
            trials[f"live{h}"] = base, h, None
    return trials


def image(words):
    return "".join(f"{w:04x}\n" for w in words)


def digest(text):
    return sha256(text.encode()).hexdigest()


def collect(folder, trials):
    recordings = {}
    for tag, (words, hint, ref) in trials.items():
        trial = folder / tag if ref else folder / "live" / tag
        n = len(ref.host) - 1 if ref else 0
        require((trial / "program.hex").read_text() == image(words), tag + " code")
        require(
            f"VERIFIED {len(words)} WORDS, {n} HOST TRANSITIONS" in (trial / "log.txt").read_text(),
            tag + " readback or simulation",
        )
        recordings[tag] = [hint, digest(image(words)), (trial / "out.txt").read_text()]
    return recordings


def verify_live(actual, hint):
    # Independent of the generated response tables. Register 05 is a
    # deliberately different choice from the stock LM77's 03 here.
    if hint:
        expected = [(1, "00"), (0, "0100"), (5, "0000"), (0, "0000")]
    else:
        expected = [(1, "00"), (0, "0c00"), (0, "0c00"), (0, "0e00")]
    probe = actual.calls[3]
    require(
        probe.address == 0x37 and probe.command == b"" and probe.reply is None,
        "unexpected answer to unlisted address",
    )
    reads = actual.calls[:3] + actual.calls[4:]
    for request, (register, data) in zip(reads, expected, strict=True):
        require(
            request.address == 0x48
            and request.command == bytes([register])
            and request.reply == bytes.fromhex(data),
            "live branch",
        )
        require(
            actual.rises[request.data_start + 1][0] - actual.rises[request.data_start][0] == 2500,
            "400 kHz data clock",
        )


def check_rows(rows):
    """Reject a change in target ownership while SCL is high, even between samples."""
    require(rows[0] == (0, 3, 0) and rows[-1][1:] == (3, 0), "missing idle")
    for (t, host, pull), (u, nxt, drive) in zip(rows, rows[1:]):
        if drive != pull:
            require(nxt == host and not (host & 2), f"target changed on high SCL at {u}")
        require(u > t, "time order")
    return decode(rows)


def grade(cases, control, records):
    edges, twins = conflicts(cases)
    same, _ = conflicts(control)
    require(
        edges
        == [
            dict(
                names=["lm77", "lm92"],
                rise=71,
                ns=205040,
                target_pull_low=[1, 0],
                controller_diverges_ns=292160,
            )
        ],
        "stock conflict",
    )
    require(same == [dict(edges[0], rise=70, ns=202400)], "32 C conflict")
    require(twins == [["lm83", "max1668"]], "indistinguishable inputs")
    require(set(records) in ({"rtl"}, {"rtl", "gates"}), "models")
    counts = {}
    for model, captures in records.items():
        planned = suite(cases, control, model)
        require(set(captures) == set(planned), "trial inventory")
        counts[model] = len(planned)
        live = {}
        for tag, (words, hint, ref) in planned.items():
            h, sha, text = captures[tag]
            require(sha == digest(image(words)) and hint == h, tag + " image or input")
            rows = [tuple(map(int, s.split())) for s in text.splitlines()]
            actual = check_rows(rows)
            if ref is None:
                verify_live(actual, hint)
                live[hint] = actual
            elif tag.startswith("cross-"):
                other = first_two(cases["lm77" if hint else "lm92"])
                require(actual.host == ref.host and actual == other, tag + " crossed response")
                _, fail = divergence(actual, ref)
                require(fail[:2] == (71, 205040), tag + " first wrong bit")
            else:
                require(actual == ref, model + " " + tag + " host, sampled drive or bytes")
            # Compare every recorded transition across models and on the 25
            # runs whose static hint is immaterial, including between samples.
            key = tag.removeprefix("alt-")
            require(text == records["rtl"][key][2], tag + " transition mismatch")
        require(
            divergence(live[1], live[0]) == (265407, (71, 188107, 1, 0)), "controller branch timing"
        )
    programs = {}
    for kind, dataset in (("stock", cases), ("common_32C", control)):
        words = assemble(dataset)
        programs[kind] = dict(words=len(words), hex_sha256=digest(image(words)))
    assignments = hints(cases)
    return dict(
        engine=0,
        clock_hz=50_000_000,
        programs=programs,
        runs=counts,
        netlist_sha256=FREEZE["netlist"] if "gates" in records else None,
        archive_drivers=len(cases),
        addresses=len({c.calls[0].address for c in cases.values()}),
        stock_exchanges=sum(len(c.calls) for c in cases.values()),
        stock_scl_rises=sum(len(c.rises) for c in cases.values()),
        stock_response_bytes=sum(len(x.reply or b"") for c in cases.values() for x in c.calls),
        conflicts=edges,
        same_temperature_conflicts=same,
        indistinguishable=twins,
        primary_hint_one=[name for name, h in assignments.items() if h[0] == 1],
        alternative_hint_checked_on_rtl=sum(len(h) == 2 for h in assignments.values()),
        swapped_hint_first_error_rise=edges[0]["rise"],
        live_branches=["00", "05"],
        live_first_different_sample_ns=188107,
        live_controller_diverges_ns=265407,
    )


def write(out, cases, control, records):
    result = grade(cases, control, records)
    text = json.dumps(records, separators=(",", ":"), sort_keys=True)
    (out / "captures.xz").write_bytes(lzma.compress(text.encode()))
    (out / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="fresh simulation in this new folder")
    parser.add_argument("--physical", type=Path, help="also simulate gates from Buscraft-physical.zip")
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    cases = stock()
    control = equal_temperature(cases)
    if args.out:
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=False)
        records = {}
        for model in ["rtl", "gates"] if args.physical else ["rtl"]:
            trials = suite(cases, control, model)
            folder = out / model
            kit = args.physical if model == "gates" else None
            build(folder, kit)
            build(folder / "live", kit, live=True)

            def launch(tag):
                words, hint, ref = trials[tag]
                run(folder if ref else folder / "live", tag, words, ref.host if ref else (), hint)
                print(model, tag, flush=True)

            with ThreadPoolExecutor(args.jobs) as workers:
                list(
                    workers.map(
                        launch,
                        sorted(trials, key=lambda k: -len(trials[k][2].host) if trials[k][2] else 0),
                    )
                )
            records[model] = collect(folder, trials)
        result = write(out, cases, control, records)
    else:
        if args.physical:
            parser.error("--physical requires --out")
        records = json.loads(lzma.decompress((HERE / "captures.xz").read_bytes()))
        result = grade(cases, control, records)
        require(result == json.loads((HERE / "results.json").read_text()), "report mismatch")
    print(
        "PASS",
        result["stock_exchanges"],
        "stock exchanges and",
        result["stock_scl_rises"],
        "rises per model",
        result["runs"],
    )
    print("One conflicting pair. The first wrong sample under swapped hints is rise 71.")
    print("Same temperature: rise 70. Live controller: both branches passed.")


if __name__ == "__main__":
    main()
