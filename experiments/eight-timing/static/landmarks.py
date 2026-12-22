# SPDX-License-Identifier: Apache-2.0
"""Conditional response bounds for eight unchanged receive_eight programs."""
import argparse
from decimal import Decimal, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path
import sys

T = 20  # ns
H = 20833  # DALI half-bit, in clocks
F = 400  # T55xx field clock, in clocks


def path(start, end, *, yes=(), no=(), count=None, armed=False):
    # True means take JPIN or execute the skip on SKIP_NE.
    return dict(start=start, stop=end, count=count, armed=armed,
                predicates={**dict.fromkeys(yes, True), **dict.fromkeys(no, False)})


def landmark(origin, source, target, budget, paths, condition, *,
             poll=0, offset=0, earliest=None):
    """Offset is the triggering signal's known time relative to the profile origin."""
    pin, edge = source
    out, bank, transition = target
    return dict(origin=origin, input=pin, edge=edge, output=out, bank=bank,
                transition=transition, budget_ns=budget, earliest_ns=earliest,
                condition=condition, poll_extra_ticks=poll, offset_ticks=offset,
                paths=paths)


def declarations():
    # The first named event of each role is its sole engine-selection path.
    result = {}
    swd = result["swd"] = {}
    swd["data"] = landmark(
        "SWCLK fall", (0, "fall"), (1, "outputs", "either"), 920,
        [path(pc, pc, armed=True) for pc in (50, 197, 202, 207, 212, 217, 227)],
        "ACK after bit one, read data or read parity. TX ready and SWDIO enabled.")
    for name, stop, bank in (("ack_enable", 48, "oe"), ("ack_data", 47, "outputs")):
        swd[name] = landmark(
            "first ACK slot SWCLK fall", (0, "fall"), (1, bank, "rise"), 920,
            [path(44, stop), path(191, stop + 147)],
            "Valid write or read. First OK bit is one. Data may already be high.")
    swd["release"] = landmark(
        "last target sample rise", (0, "rise"), (1, "oe", "fall"), 1900,
        [path(52, 54), path(228, 230)],
        "Final write ACK or read parity. Hold through +80 ns.", earliest=80)

    mw = result["microwire"] = {}
    mw["data"] = landmark(
        "SK rise", (1, "rise"), (3, "outputs", "either"), 400,
        [path(61, 62, no=[61])],
        "D7 through D0. CS high and DO enabled. PC 60/61 poll active.", poll=1)
    for name, stop, bank, level in (("dummy_enable", 54, "oe", "rise"),
                                    ("dummy_data", 53, "outputs", "fall")):
        mw[name] = landmark(
            "SK rise for address A0", (1, "rise"), (3, bank, level), 400,
            [path(47, stop, no=[47, 50], count=1)],
            "READ at 0x12. PC 46/47 poll active. Latch may already be low.", poll=1)
    mw["release"] = landmark(
        "CS fall", (0, "fall"), (3, "oe", "fall"), 300, [path(64, 65)],
        "Eight data clocks complete. Waiting for deselection.")

    one = result["onewire_link"] = {}
    for name, delta, edge, earliest, limit in (
            ("read_zero", 3, "rise", 6000, 14000),
            ("read_release", 5, "fall", 14000, 69000)):
        one[name] = landmark(
            "read slot DQ fall", (0, "fall"), (0, "oe", edge), limit,
            [path(pc, pc + delta, no=[pc + 2])
             for pc in (257, 267, 278, 288, 298, 308, 318, 328, 339)],
            "Zero bit. Strobe released after 6 us. Low must cover +14 us.",
            earliest=earliest)
    one["presence"] = landmark(
        "reset release", (0, "rise"), (0, "oe", "rise"), 60000,
        [path(104, 106)], "Qualified reset. Data latch stays low.", earliest=15000)
    one["presence_width"] = landmark(
        "presence OE rise", (None, "rise"), (0, "oe", "fall"), 240000,
        [path(106, 109)], "One uninterrupted presence pulse.", earliest=60000)

    result["dali"] = dict(reply=landmark(
        "end of 38-half query", (0, "fall"), (0, "oe", "rise"), 22*H*T,
        [path(3, 133, yes=[106],
              no=[6, 10, 14, 18, 27, 31, 35, 41, 45, 49, 67, 71, 75, 81,
                  85, 89, 101, 108, 116, 121, 125, 132])],
        "Start of valid 01 98 query after DTR0 load. Stop and idle high.",
        offset=-38*H, earliest=7*H*T))

    # A truncated three-bit command times out during the tentative fourth bit.
    direct = [path(104, 134, yes=[104, *range(107, match, 2)], no=[match, 130])
              for match in (107, 109, 111, 113, 115)]
    regular = path(56, 134, yes=[56], no=[61, 66, 123, 130])
    result["t55xx"] = dict(first_high=landmark(
        "final field rise", (0, "rise"), (1, "outputs", "rise"), 256*F*T,
        direct + [regular],
        "Last gap poll active. Blocks 2–6 or short command. Field remains high.",
        poll=F-1, earliest=64*F*T))

    # catalogue dual(): first transition at tick 104, plus 300 for DCF77.
    # The bound spans all 256 low bytes, including the longest checksum train.
    am_last = max(104 + 17375 + 40*975 + 525*(5 + bin(x).count("1") +
                  bin((226+x) % 256).count("1")) for x in range(256))
    uart = (3, "outputs", "fall")
    result["am230x"] = dict(report=landmark(
        "last checksum fall", (0, "fall"), uart, (73500 + 1250 - am_last)*T,
        [path(pc, 354, yes=[pc], no=[349]) for pc in (335, 342)],
        "Short or long checksum bit, active poll, valid sum.", poll=1, earliest=0))
    result["dcf77"] = dict(report=landmark(
        "closing marker rise", (0, "fall"), uart, (32000 + 1250 - 31404)*T,
        [path(22, 213, yes=[22, 40], no=[32, 42, 208])],
        "Closing 50-clock pulse, active short-fall poll, index 59 and valid minute.",
        poll=1, offset=50, earliest=0))
    result["ir_rc6"] = dict(report=landmark(
        "leader fall plus 52T", (0, "fall"), uart, (75000 + 1250 - 104 - 52*1111)*T,
        [path(3, 168, yes=[6, 9, 12, *range(15, 91, 3), *range(95, 159, 9),
                           *range(98, 162, 9), 165])],
        "Valid leader, header, Manchester pairs and final idle. Either command bit.",
        offset=-52*1111, earliest=0))
    return result


def leg(record):
    if min(record["min"], record["max"]) < 0:
        raise ValueError("negative routed slack")
    return T - record["max"]


def base(view, engine, item):
    i, j = item["input"], item["output"]
    leg(view["global_slack"])
    back = leg(view[item["bank"]][engine][j][j])
    if i is None:  # Output width. Use zero delay for the first transition.
        return back
    leg(view["sync"][engine][i])
    if item["bank"] == "outputs":
        leg(view["commit"][engine][i][j])
    return 3*T + leg(view["inputs"][engine][i][i]) + back


def ceil_ns(value):
    return float(value.quantize(Decimal(".001"), rounding=ROUND_CEILING))


def forecast(repo, trial):
    sys.path.insert(0, str(repo))
    from experiments.build7.certificates.analyze import interval
    table = (repo / "experiments/pin-deadlines/routes/routes.json").read_bytes()
    routes = json.loads(table, parse_float=Decimal)
    views = {k.split("_")[0]: v for k, v in routes["corners"].items()}
    if (len(routes["corners"]) != 3 or set(views) != {"slow", "typ", "fast"}
            or routes["period_ns"] != T or routes["input_delay_ns"] != 10
            or routes["output_delay_ns"] != 10):
        raise ValueError("unexpected timing screen")
    lock = json.loads((trial / "firmware-lock.json").read_bytes())
    roles = {}
    for role, items in declarations().items():
        image = (trial / "handins" / role / "image.hex").read_bytes()
        digest = sha256(image).hexdigest()
        words = [int(x, 16) for x in image.split()]
        if digest != lock[role]["first_image_sha256"] or len(words) != lock[role]["words"]:
            raise ValueError(f"{role} does not match firmware lock")
        primary = next(iter(items))
        costs = [max(base(v, e, items[primary]) for v in views.values()) for e in range(4)]
        e = min(range(4), key=costs.__getitem__)
        for item in items.values():
            for p in item["paths"]:
                p["matched"] = words[p["start"]] >> 12 == 8
                span, _ = interval(words, **p)
                p["ticks"] = span
            steps = max(p["ticks"][1] for p in item["paths"])
            ticks = steps + item["poll_extra_ticks"] + item["offset_ticks"]
            bounds = {name: ceil_ns(base(v, e, item) + T*ticks)
                      for name, v in views.items()}
            item.update(by_view=bounds, bound_ns=max(bounds.values()),
                        margin_ns=round(item["budget_ns"] - max(bounds.values()), 3))
        roles[role] = dict(engine=e, primary=primary, image_sha256=digest,
                           candidate_base_ns=list(map(ceil_ns, costs)), landmarks=items)
    return dict(schema=1, period_ns=T, external_each_way_ns=10,
                routes_sha256=sha256(table).hexdigest(), roles=roles)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, required=True)
    cli.add_argument("--trial", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(forecast(args.repo.resolve(), args.trial.resolve()), indent=2))
