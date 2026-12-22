# SPDX-License-Identifier: Apache-2.0
"""Grade pin histories without inferring deadlines or alignments from a run."""

from collections import defaultdict
from decimal import Decimal
import csv
from forecast import (
    HERE,
    T,
    ENGINES,
    check,
    digest,
    forecast_at,
    host,
    inputs,
    json,
    lzma,
    receiver,
    seed,
)
from fixture import timed


def load(role, index):
    records = json.loads(
        lzma.decompress((HERE / "numbers" / (role + ".json.xz")).read_bytes())
    )
    case = records["cases"][index]
    check(
        case["index"] == index
        and records["role"] == role
        and records["engine"] == ENGINES[role],
        "case binding",
    )
    return records, case


def bind(archive, role, choice, path):
    records, case = load(role, choice["index"])
    image = archive / "experiments/build7/receive_eight/handins" / role / "image.hex"
    check(
        digest(image) == records["image"] and records["engine"] == choice["engine"],
        "image/engine mismatch",
    )
    plan = inputs.prepare(archive, seed(role, choice["index"]), role, path)
    check(
        digest(path / "host.txt") == case["host"]
        and digest(path / "expect.json") == case["expected"],
        "stimulus changed",
    )
    return image, plan, records, case


def transitions(path):
    prev = None
    events = []
    with path.open() as f:
        for n, row in enumerate(csv.DictReader(f)):
            state = [int(row[k], 16) for k in ("oe", "out")]
            if n == 0:
                initial = state
            else:
                for k, x in enumerate(state):
                    for i in range(8):
                        if (x ^ prev[k]) & (1 << i):
                            events.append([int(row["ps"]), k, i, (x >> i) & 1])
            prev = state
    return initial, events


def measures(role, events, pcs, points, meta, delay):
    # All reported latencies use the peer's clock, including both 10 ns legs.
    values = defaultdict(list)

    def anchor(pin, level, t):
        return max(
            b[0] * T
            for a, b in zip(points, points[1:])
            if b[0] * T < t
            and ((a[1] ^ b[1]) >> pin) & 1
            and (b[1] >> pin) & 1 == level
        )

    pos = 0
    new_tag = False
    for (ts, k, pin, b), pc in zip(events, pcs):
        t = ts + 20000 - delay
        if role == "microwire":
            key = {54: "dummy_enable", 53: "dummy_data", 62: "data", 65: "release"}[pc]
            when = anchor(0, 0, t) if pc == 65 else anchor(1, 1, t)
        elif role == "swd":
            key = (
                "release"
                if pc in (54, 230)
                else "ack_enable"
                if k == 0
                else "ack_data"
                if pc in (47, 194)
                else "data"
            )
            when = anchor(0, int(key == "release"), t)
        elif role == "onewire_link":
            if pc == 106:
                key = "presence"
                when = anchor(0, 1, t)
                presence = t
            elif pc == 109:
                key = "presence_width"
                when = presence
            else:
                key = "read_zero" if b else "read_release"
                when = anchor(0, 0, t)
        elif role == "t55xx":
            if pc == 133:
                new_tag = True
            if pc != 134 or not b or not new_tag:
                continue
            new_tag = False
            key = "first_high"
            when = meta["requests"][pos]["release"] * T
            pos += 1
        elif role == "dali":
            if pc != 133:
                continue
            key = "reply"
            when = (
                [x for x in meta["frames"] if x["reply"] is not None][pos]["start"]
                + 38 * 20833
            ) * T
            pos += 1
        else:
            if pc != {"dcf77": 213, "am230x": 354, "ir_rc6": 168}[role]:
                continue
            key = "report"
            when = meta["windows"][pos]["first_ns"] * 1000
            pos += 1
        values[key].append(t - when)
    return values


def compare(role, corner, records, case, points, meta, initial, events, delay):
    pred = forecast_at(records, case, corner)
    check(
        initial[0] == case["initial"][0] and initial[1] & 15 == case["initial"][1],
        "initial mapped outputs",
    )
    check(
        [e[1:] for e in events] == [r[:3] for r in pred],
        "unexpected, missing or reordered output transition",
    )
    bad = []
    errors = []
    margins = []
    for row, (t, *_), (_, _, _, lo, model, hi, pc) in zip(
        range(len(pred)), events, pred
    ):
        if not lo <= t <= hi:
            bad.append(dict(row=row, pc=pc, ps=t, earliest=lo, latest=hi))
        errors.append(t - model)
        margins.append(hi - t)
    schema = json.loads((HERE / "landmarks.json").read_text())["roles"][role]
    check(
        schema["engine"] == records["engine"]
        and schema["image_sha256"] == records["image"],
        "landmark inputs",
    )
    values = measures(role, events, [r[-1] for r in pred], points, meta, delay)
    static = {}
    for key, vs in values.items():
        rule = schema["landmarks"][key]
        bound = int(Decimal(str(rule["by_view"][corner])) * 1000)
        static[key] = dict(
            n=len(vs),
            first_ps=min(vs),
            last_ps=max(vs),
            bound_ps=bound,
            late=sum(x > bound for x in vs),
            budget_ps=rule["budget_ns"] * 1000,
        )
    check(schema["primary"] in static, "primary landmark absent")
    return dict(
        changes=len(errors),
        outside_window=bad,
        late=sum(x < 0 for x in margins),
        min_margin_ps=min(margins),
        exact=errors.count(0),
        min_error_ps=min(errors),
        max_error_ps=max(errors),
        primary=schema["primary"],
        landmarks=static,
    )


def score(archive, role, corner, choice, path, prepared):
    image, plan, records, case = bind(archive, role, choice, prepared)
    receipt = json.loads((path / "receipt.json").read_text())
    delay = choice["delay_ps"]
    check(
        receipt["status"] == "capture-complete"
        and receipt["upload_verified"]
        and receipt["engine"] == choice["engine"]
        and receipt["corner"] == corner
        and receipt["delay_ps"] == delay
        and receipt["image_sha256"] == digest(image)
        and receipt["peer_sha256"] == case["host"]
        and receipt["pins_sha256"] == digest(path / "pins.csv"),
        "expected complete, bound recording",
    )
    check(
        receipt["netlist_sha256"]
        == "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a",
        "netlist",
    )
    check(
        [receipt["clock_rise_ps"], receipt["clock_fall_ps"]]
        == {"slow": [223, 194], "typ": [156, 134], "fast": [116, 104]}[corner],
        "clock wire",
    )
    points = host(prepared / "host.txt")
    integrity = timed.check_trace(path / "pins.csv", points, delay)
    initial, events = transitions(path / "pins.csv")
    peer = receiver(points, initial, events, delay)
    functional = inputs.grade(archive, role, prepared, peer)
    try:
        stats = compare(
            role,
            corner,
            records,
            case,
            points,
            plan["metadata"],
            initial,
            events,
            delay,
        )
        ok = not stats["outside_window"] and not any(
            x["late"] for x in stats["landmarks"].values()
        )
    except ValueError as e:
        stats, ok = dict(failure=str(e)), False
    ok = (
        ok
        and receipt["running"]
        and not integrity["drive_overlap_rows"]
        and functional["outcome"] == "pass"
    )
    return dict(
        role=role,
        corner=corner,
        passed=ok,
        integrity=integrity,
        profile=functional,
        timing=stats,
    )
