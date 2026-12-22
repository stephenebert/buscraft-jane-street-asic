#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retrospective SPI CRC check, 50 MHz core, 190 ns half period, 50 ns setup and hold."""
import argparse
import json
from itertools import product
from math import ceil

from model import HALF, LEAD, LIMIT, TICK, WIRE, Inputs, Outputs, crc, execute, grade, poll_sites, schedule
from recordings import BYTES, PHASES, calibrate, decode
from sources import IMAGES, VIEWS, image, pin_archive, require


def nominal(routes):
    """Convert de-embedded nominal STA thresholds to ps and add the fixture wires once."""
    inp = Inputs(*(WIRE-round(1000*routes[pin][edge]["boundary_ns"]) for pin, edge in (
        ("CS", "fall"), ("SCLK", "rise"), ("SCLK", "fall"), ("MOSI", "rise"), ("MOSI", "fall"))))
    out = Outputs(*(WIRE+round(1000*routes[pin][edge]["delay_ns"]) for pin, edge in (
        ("OE", "rise"), ("MISO", "rise"), ("MISO", "fall"), ("OE", "fall"))))
    return inp, out


def bounds(programs, screen, routes):
    """Only for an already-running falling-edge poll with CS low, through SHIFT."""
    sites = [site for words in programs.values() for site in poll_sites(words)]
    # One capture phase, two synchronizer ticks, one extra poll tick, then the exit path.
    logic = (1+2+1+max(stop-start for start, stop in sites))*TICK
    global_ps = routed_ps = 0
    for view, pins in routes.items():
        s = screen["corners"][view]
        require(s["full_chip_fixed_io_hold_ns"] >= 0 and s["full_chip_fixed_io_setup_ns"] >= 0
                and all(min(e["max"], e["min"]) >= 0 for pin in pins.values() for e in pin.values()),
                "negative timing slack")
        global_ps = max(global_ps, logic + 2*(TICK - 1000*s["full_chip_fixed_io_setup_ns"]))
        slacks = pins["SCLK"]["fall"]["max"] + min(e["max"] for e in pins["MISO"].values())
        routed_ps = max(routed_ps, logic + 2*TICK - 1000*slacks)
    return ceil(global_ps), ceil(routed_ps)


def summary(grades):
    return dict(count=len(grades), passed=sum(g.passes() for g in grades),
                setup_ps=min(min(g.setup) for g in grades), hold_ps=min(min(g.hold) for g in grades))


def verify_grid(name, words, raw, pins, calibrated):
    """Predict without using any 190 ns recordings, then compare at the host."""
    inp, out = nominal(pins)
    frames = {(p, b): execute(words, p, b, inp) for p, b in product(PHASES, BYTES)}
    estimates = {key: grade(f.changes(out), *key) for key, f in frames.items()}
    predictions = {key: f.changes(calibrated) for key, f in frames.items()}
    captures = decode(raw, name, HALF)
    observed = {key: grade(changes, *key) for key, changes in captures.items()}
    residual = max(abs(a-b) for key in observed for a, b in
                   zip(estimates[key].setup + estimates[key].hold, observed[key].setup + observed[key].hold))
    for key in observed:
        require(predictions[key] == captures[key], f"{name} change mismatch at {key}")
        require(estimates[key].passes() == observed[key].passes(), f"{name} grade mismatch at {key}")
    return estimates, observed, residual


def phase_bins(inp):
    """A cut starts the first phase where a particular synchronized event moves a tick."""
    # LEAD and 2*HALF are multiples of TICK. MOSI starts at CS and updates on falling edges.
    offsets = (inp.select, inp.one, inp.zero, inp.rise, HALF+inp.fall, HALF+inp.one, HALF+inp.zero)
    cuts = sorted({0, TICK, *(-x % TICK for x in offsets)})
    return list(zip(cuts, cuts[1:]))


def sweep(words, inp, out):
    """All integer-ps offsets in [0, 20 ns) × every request, deterministic delays only."""
    passed = 0
    least_setup = least_hold = 100*HALF
    for lo, stop in phase_bins(inp):
        width = stop - lo
        for byte in range(256):
            changes = execute(words, lo, byte, inp).changes(out)
            a, b = grade(changes, lo, byte), grade(changes, stop-1, byte)
            # No host sample crosses a transition. Setup increases and hold decreases 1:1.
            require(all(y-x == width-1 for x, y in zip(a.setup, b.setup)), "sample crossing")
            setup, hold = min(a.setup), min(a.hold)
            least_setup = min(least_setup, setup)
            least_hold = min(least_hold, min(b.hold))
            passed += max(0, min(width, hold-LIMIT+1) - max(0, LIMIT-setup))
    return passed, least_setup, least_hold


def witness(original, programs, routes, calibrated):
    key = min(original, key=lambda k: min(original[k].setup))
    setups = original[key].setup
    i = setups.index(min(setups))
    view, phase, byte = key
    inputs, _ = nominal(routes[view])
    print(f"\nWorst recorded setup at {view}, offset {phase/1000:g} ns, {byte:02X} -> {int(crc(byte),2):02X}")
    for name in ("base", "pilot"):
        words = programs[name]
        f = execute(words, phase, byte, inputs)
        g = grade(f.changes(calibrated[view]), phase, byte)
        s = f.shifts[i]
        fall = phase + 1 + LEAD + (15+2*i)*HALF
        print(f"  {name:5} reply bit {i+1} (MSB first): SCLK visible +{(s.visible-fall)/1000:.3f} ns,"
              f" poll PC {s.pc-2} +{(s.poll-s.visible)//TICK} tick, CS PC {s.pc-1}, SHIFT PC {s.pc},"
              f" setup {g.setup[i]/1000:.3f} ns")


def sensitivity(words, pins):
    """Stress a late CS capture with a conservative output budget. No measured failure."""
    inp, out = nominal(pins)
    cs = pins["CS"]["fall"]
    phase = ceil(1000*cs["max"])
    delta = (phase + 1 + WIRE - TICK)/1000
    require(cs["setup_ns"] < delta < cs["hold_ns"], "expected CS capture ambiguity")
    # Select next-edge capture by placing CS 1 ps beyond the model's threshold.
    # Charge nearly the full setup allowance on MISO.
    inp = inp._replace(select=TICK-phase)
    out = out._replace(fall=int(TICK-1000*pins["MISO"]["fall"]["max"]))
    trial = execute(words, phase, 255, inp)
    return phase, out.fall, min(grade(trial.changes(out), phase, 255).setup)


def main(full=False):
    programs = {name: image(name) for name in IMAGES}
    with pin_archive() as z:
        routes = json.loads(z.read("sta.json"))
        screen = json.loads(z.read("screen.json"))
        calibration = {v: calibrate(z.read("base-"+v)) for v in VIEWS}
        global_ps, routed_ps = bounds(programs, screen, routes)
        print("190 ns half period, 50 ns setup/hold, 10 ns wires, 50 MHz core")
        print(f"Conditional fall-to-data bounds, both programs: global {global_ps/1000:.3f} ns,"
              f" routed {routed_ps/1000:.3f} ns. Need <= {(HALF-LIMIT)/1000:g} ns.")
        for name, words in programs.items():
            extra, gap = schedule(words)
            print(f"{name:6} extra ticks for MOSI=1: {extra}, distance between fall polls: {gap} words")
        print("Grid (ns)       Nominal STA    Calibrated = recorded    Largest nominal")
        print("Image  Corner    Pass   Setup      Pass   Setup    Hold   error (setup/hold)")
        outcomes = {}
        for name, words in programs.items():
            all_grades = {}
            for v in VIEWS:
                estimates, observed, error = verify_grid(name, words, z.read(name+"-"+v),
                                                         routes[v], calibration[v])
                a, b = summary(estimates.values()), summary(observed.values())
                print(f"{name:6} {v.split('_')[0]:7} {a['passed']:3}/{a['count']} {a['setup_ps']/1000:7.3f}   "
                      f" {b['passed']:3}/{b['count']} {b['setup_ps']/1000:7.3f} {b['hold_ps']/1000:7.3f}"
                      f"    {error/1000:.3f}")
                all_grades.update({(v, p, x): g for (p, x), g in observed.items()})
            outcomes[name] = all_grades
            print(f"{len(words)} words: {sum(g.passes() for g in all_grades.values())}/{len(all_grades)}"
                  f" recorded passes. Misses (offset ps, byte): "
                  + (", ".join(sorted({f"({p}, {x:02X})" for (_, p, x), g in all_grades.items()
                                        if not g.passes()})) or "none"))
        witness(outcomes["base"], programs, routes, calibration)
        print("All recorded 190 ns MISO changes match after 195 ns calibration. No new simulation.")
        print("Treat the historical Icarus records as effectively missing interconnect delay. See README.")
        print("Nominal predictions omit setup/hold uncertainty at capture. No silicon guarantee.")
        if full:
            print("\nNominal STA only, all bytes and integer-ps offsets (ns)")
            for name, words in programs.items():
                for view in VIEWS:
                    passed, setup, hold = sweep(words, *nominal(routes[view]))
                    print(f"{name:6} {view.split('_')[0]:6} {passed}/{256*TICK} pass, "
                          f"minimum setup {setup/1000:.3f}, hold {hold/1000:.3f}")
            phase, fall, setup = sensitivity(programs["pilot"], routes[VIEWS[-1]])
            print(f"Sensitivity only: slow pilot FF at {phase/1000:.3f} ns, late CS capture plus"
                  f" {fall/1000:.3f} ns fall budget leaves {setup/1000:.3f} ns setup.")
            print("This combines allowances. The recordings do not cover this case.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="also enumerate nominal 1 ps phase classes")
    main(parser.parse_args().all)
