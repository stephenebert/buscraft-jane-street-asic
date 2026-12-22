# SPDX-License-Identifier: Apache-2.0
"""Retrospective SPI controls on the original request grid, including the failed control."""

from collections import Counter
import csv
import io
from itertools import product
import json
import sys

from records import ROOT, REPO, SPI, Receipts, load

sys.path.insert(0, str(ROOT / "spi"))
from check import bounds, verify_grid  # noqa: E402
from model import WIRE, HALF, Inputs, Outputs, execute, grade  # noqa: E402
from recordings import PHASES, BYTES, decode, calibrate  # noqa: E402
from sources import VIEWS, IMAGES, image, extract, pin_archive  # noqa: E402

GRID = list(product(PHASES, BYTES))


def model(c):
    inp = Inputs(
        *(
            WIRE - c["inputs"][0][pin][pin][edge]["sdfmix_boundary_ps"]
            for pin, edge in ((3, "fall"), (2, "rise"), (2, "fall"), (0, "rise"), (0, "fall"))
        )
    )
    out = Outputs(
        *(
            WIRE + c[pin][0][1][1][edge]["sdfmix_delay_ps"]
            for pin, edge in (
                ("oe", "rise"),
                ("outputs", "rise"),
                ("outputs", "fall"),
                ("oe", "fall"),
            )
        )
    )
    return inp, out


def measure(changes, p, b):
    g = grade(changes, p, b)
    return dict(
        setup=list(g.setup),
        hold=list(g.hold),
        passes=g.passes(),
        min_setup=min(g.setup),
        min_hold=min(g.hold),
        changes=[list(r) for r in changes],
    )


def predictions():
    timing = load(ROOT / "routes/routes.json")["corners"]
    pred = {}
    for v in VIEWS:
        inp, out = model(timing[v])
        d = pred[v] = dict(input_ps=inp._asdict(), output_ps=out._asdict())
        for name in IMAGES:
            words = image(name)
            d[name] = [measure(execute(words, p, b, inp).changes(out), p, b) for p, b in GRID]
    return pred


def render(rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    versions = ("previous", "prediction", "corrected")
    writer.writerow(
        [
            "view",
            "image",
            "launch_offset_ps",
            "request_hex",
            *(
                f"{v}_{label}"
                for v in versions
                for label in ("min_setup_ps", "min_hold_ps", "pass")
            ),
            "first_bit_setup_ps",
            "least_setup_bit_msb_first",
            "max_abs_setup_error_ps",
            "max_abs_hold_error_ps",
            "prediction_matches_all_changes",
        ]
    )
    for row in rows:
        current = row["corrected"]
        writer.writerow(
            [
                row["view"],
                row["image"],
                row["phase_ps"],
                f"{row['byte']:02X}",
                *(row[v][label] for v in versions for label in ("min_setup", "min_hold", "passes")),
                current["setup"][0],
                1 + current["setup"].index(current["min_setup"]),
                *(max(map(abs, row["delta_prediction"][field])) for field in ("setup", "hold")),
                current["changes"] == row["prediction"]["changes"],
            ]
        )
    return buf.getvalue()


def compare(db, pair, historic, pred):
    data = []
    for v in VIEWS:
        for name, raw in zip(IMAGES, db.job(v, pair)):
            previous = decode(historic[name + "-" + v], name, HALF)
            # Both paired frames use the pilot's file format and start from reset.
            measured = decode(raw, "pilot", HALF)
            assert list(measured) == GRID and raw.count(b"B ") == 16
            for i, (p, b) in enumerate(GRID):
                current = measure(measured[p, b], p, b)
                prior = measure(previous[p, b], p, b)
                forecast = pred[v][name][i]
                row = dict(
                    view=v,
                    image=name,
                    phase_ps=p,
                    byte=b,
                    corrected=current,
                    previous=prior,
                    prediction=forecast,
                )
                row["delta_prediction"] = {
                    field: [a - b for a, b in zip(current[field], forecast[field])]
                    for field in ("setup", "hold")
                }
                data.append(row)
    assert (
        len(data) == 96 and render(data).encode() == (ROOT / pair / "results.csv").read_bytes()
    ), pair
    return data


def verify(db):
    images, historic = extract(REPO)
    for name, raw in images.items():
        assert raw == (ROOT / "spi" / (name + ".hex")).read_bytes()
    with pin_archive() as z:
        assert {k: z.read(k) for k in z.namelist()} == historic
    commands = "".join(f"{HALF} {p} {b} 0\n" for p, b in GRID)
    assert commands.encode() == db.files["spi_control/commands.txt"]
    pred = predictions()
    assert pred == db.get("spi_control/predictions.json")
    programs = {name: image(name) for name in IMAGES}
    routes = json.loads(historic["sta.json"])
    _, bound = bounds(programs, json.loads(historic["screen.json"]), routes)
    # The historical control independently learns output timings from 195 ns frames.
    # It must be kept separate from the prospective SDF-based predictions above.
    for view in VIEWS:
        prior_output = calibrate(historic["base-" + view])
        for name, words in programs.items():
            verify_grid(name, words, historic[name + "-" + view], routes[view], prior_output)
    print(f"SPI poll path bound {bound / 1000:.3f} ns, setup budget {HALF / 1000 - 50:.0f} ns")
    native, units = [compare(db, pair, historic, pred) for pair in SPI]
    for a, b in zip(native, units):
        assert a["previous"] == b["previous"] and a["prediction"] == b["prediction"]
    for label, rows, key in [
        ("historical", native, "previous"),
        ("prediction", native, "prediction"),
        ("spi_control", native, "corrected"),
        ("spi_units", units, "corrected"),
    ]:
        stats = []
        for name in IMAGES:
            group = [r[key] for r in rows if r["image"] == name]
            passed = sum(r["passes"] for r in group)
            minimum = min(r["min_setup"] for r in group)
            stats.append(f"{name} {passed}/{len(group)}, min setup {minimum / 1000:.3f} ns")
        print(f"  {label:12}  " + "    ".join(stats))
    for label, rows in zip(SPI, (native, units)):
        errors = [
            Counter(y for r in rows for y in r["delta_prediction"][field])
            for field in ("setup", "hold")
        ]
        if label == "spi_units":
            assert errors == [{0: 768}, {0: 672, -10: 96}]
        print(
            f"  {label:12}  exact setup {errors[0][0]}/768, hold {errors[1][0]}/768, "
            f"{sum(r['prediction']['passes'] != r['corrected']['passes'] for r in rows)} grade disagreements"
        )
    assert all(r["corrected"] == r["previous"] for r in native)


if __name__ == "__main__":
    verify(Receipts())
