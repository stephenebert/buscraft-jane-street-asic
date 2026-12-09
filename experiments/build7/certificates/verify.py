# SPDX-License-Identifier: Apache-2.0
"""Offline Build 7 timing certificates. No EDA tools or network required."""
import argparse
import json
from zipfile import ZipFile

from .analyze import require
from .evidence import (
    BASE, NETLIST, OUT, ROOT, VIEWS, archive, check_hash, crc_trace, inputs,
    lin_smb, pins, pxx_trace, receipt, sd_trace, transitions,
    usb_device_trace, usb_tx_trace,
)
from .windows import images, static

REPORT = OUT / "intervals.json"
T = 20


def constrain(rows, timing, audit):
    """Independent of trace data. All slack values refer to the 10 ns I/O screen."""
    require(timing["clock_ns"] == T and timing["external_delay_each_way_ns"] == 10
            and timing["run_id"] == "47674780883"
            and audit["netlist_sha256"] == NETLIST, "STA identity")
    for view in VIEWS:
        sta = timing["corners"][view]
        slack = audit["views"][view]["slack_ns"]
        require(all(seg[t] >= 0 for seg in slack.values() for t in ("min", "max"))
                and sta["full_chip_fixed_io_hold_ns"] >= 0
                and sta["full_chip_fixed_io_setup_ns"] >= 0, "negative STA slack")
        leg = T - sta["full_chip_fixed_io_setup_ns"]
        for r in rows.values():
            kind = r["kind"]
            elapsed = T * r["cycles"][1]
            if kind == "sample":
                continue
            if kind == "edge":
                io = sum(T - slack[k]["max"] for k in ("input", "output"))
                bound = elapsed + 3 * T + io
                require(abs(bound - sta["response_bound_ns"]) < 1e-5, "endpoint arithmetic")
            elif kind == "reply":
                bound = elapsed + (3 + r.get("poll_extra_cycles", 0)) * T + 2 * leg
            else:
                require(kind == "width", "unknown interval kind")
                bound = elapsed + leg
            r.setdefault("upper_ns", {})[view] = round(bound, 6)


def compare(row, view, ps):
    require(ps and min(ps) > 0, "nonpositive or absent measurement")
    require(max(ps) <= row["upper_ns"][view] * 1000, "SDF exceeds calculated bound")
    return dict(samples=len(ps), min_ps=min(ps), max_ps=max(ps))


def uart_eye(rows, periods_ps):
    # The start edge is asynchronous. Allow a whole tick to its first sample.
    # Later samples use the same synchronizer, whose constant delay cancels.
    ticks = [rows[f"uart{pc}"]["cycles"] for pc in range(5, 22, 2)]
    samples = [(i, lo, hi, p) for i, (lo, hi) in enumerate(ticks, 1) for p in periods_ps]
    return dict(after_bit_opens=min(lo * T * 1000 - i * p for i, lo, _, p in samples),
                before_bit_closes=min((i + 1) * p - (hi + 1) * T * 1000
                                      for i, _, hi, p in samples))


def check_observations(result):
    rows = result["windows"]
    bound = receipt("hx711-bound.json")
    audit = json.loads((ROOT / "experiments/build7/timing_audit/result.json").read_bytes())
    constrain(rows, bound, audit)
    hx = json.loads((OUT.parent / "hx711-sdf.json").read_bytes())
    spi = receipt("spi_modes_delay/result.json")
    i2c = receipt("i2c_fast_delay/result.json")
    can = receipt("can_transceiver/receipt.json")
    buses = receipt("concurrent.json")
    history = receipt("history.json")
    device = receipt("usb_device/receipt.json")
    census = json.loads((OUT.parent / "census/delay-inputs.json").read_bytes())
    tx_path = ROOT / "experiments/build7/packets/usb"
    usb = receipt((tx_path / "receipt.json").resolve())
    packed = ZipFile(OUT / "prior-captures.zip")
    uart = json.loads(packed.read("uart/results.json"))
    uart_src = json.loads(packed.read("uart/inputs-without-command.json"))
    for source in (uart_src["input_sha256"], census["inputs"], can["propagation"]["inputs"]):
        require(source["tt_um_stephen_ebert_flex6.nl.v"] == NETLIST, "routed model")
    for name in ("flex_core", "flex_top_6", "flex_loader", "shared_sram"):
        key = name + ".v"
        check_hash((ROOT / "src" / key).read_bytes(), uart_src["input_sha256"][key])

    def image(name, expected):
        require(result["images"][name]["sha256"] == expected, name + " firmware")

    image("hx", hx["image_sha256"])
    image("uart", uart_src["experiment_sha256"]["improvements/uart/images/rx-20m.hex"])
    image("lin", buses["images"]["lin.hex"]["sha256"])
    image("smbus", buses["images"]["smbus.hex"]["sha256"])
    image("can", can["engines"][2]["hex_sha256"])
    image("device", device["images"][3]["sha256"])
    image("usb", usb["image"])
    image("i2c", i2c["measurements"]["adaptive"]["image_sha256"])
    for mode in range(4):
        image("spi" + str(mode), spi["firmware"][str(mode)]["sha256"])
    require([rows[f"uart{pc}"]["cycles"][1] for pc in range(5, 22, 2)] ==
            uart["sample_ticks"], "UART sample positions")
    result["uart_ideal_ps"] = uart_eye(rows, (49020, 50000, 51020))
    require(result["uart_ideal_ps"] == uart["ideal_bounds_ps"], "UART ideal margin")
    spi_zip = archive(OUT.parent / "spi_modes_delay/captures.zip", spi["captures_sha256"])
    i2c_zip = ZipFile(OUT.parent / "i2c_fast_delay/captures.zip")
    tx_zip = archive(tx_path / "captures.zip", usb["archive"])
    dev_zip = archive(OUT.parent / "usb_device/captures.zip", device["zip_sha256"])
    result["observations"] = {}
    for view in VIEWS:
        n = "nom_" + view
        speed = view.split("_")[0]
        obs = result["observations"][view] = {}
        sdf = census["views"][n]["adapted"]
        for source in (spi["views"], i2c["views"], uart_src["corners"], can["propagation"]["views"]):
            require(source[n]["adapted"] == sdf, "SDF mismatch")
        require(usb["views"][n] == sdf, "USB delay view")

        def record(keys, values):
            names = keys.split()
            # A trace can pool several paths only when every bound agrees.
            require(len({rows[k]["upper_ns"][view] for k in names}) == 1, "ambiguous bound")
            obs[keys] = compare(rows[names[0]], view, values)

        sample = hx["records"][n + "/archived-out10"]
        require(hx["passed_nominal"] and sample["misses"] == 0
                and sample["input_ns"] == sample["output_ns"] == 10, "HX711 sweep")
        key = "hx6 hx11 hx16 hx20"
        record(key, [round(sample[limit] * 1000) for limit in ("min_ns", "max_ns")])
        obs[key]["samples"] = sample["count"]

        for mode in range(4):
            key = "spi" + str(mode)
            m = spi["measurements"][n]["modes"][str(mode)]
            data = pins(check_hash(spi_zip.read(f"{n}/{mode}.csv"), m["capture_sha256"]))
            start, = transitions(data, 3, 8, False)
            end, = transitions(data, 3, 8, True)
            require(end - start == m["cs_low_ps"], "CS duration")
            record(key, [end - start])
            times = [t for t in transitions(data, 3, 4, mode < 2) if start < t < end]
            require(len(times) == 32, "SPI clocks")
            for i, (a, b) in enumerate(zip(times, times[1:])):
                field = "interbyte_cycles" if i % 8 == 7 else "within_byte_cycles"
                require(b - a in [x * T * 1000 for x in rows[key][field]], "SPI period")

        checked = json.loads(packed.read(n + "/checked.json"))
        image("crc", checked["image"])
        require(checked["sdf"] == sdf, "CRC view")
        record("crc69 crc75", crc_trace(packed.read(n + "/crc.pins"), checked))
        obs["crc_failed_at_190ns"] = sum(bool(r["errors"]) for r in checked["rows"]
                                          if r["half_ps"] == 190000)

        for test in ("combined", "stretched"):
            expected = i2c["measurements"]["adaptive"][test][n]["sha256"]["pins.csv"]
            trace = pins(check_hash(i2c_zip.read(f"adaptive/{test}/{n}/pins.csv"), expected))
            falls = transitions(trace, 3, 2, False)
            if test == "combined":
                record("i2c", [falls[1] - falls[0]])
            else:
                release, = transitions(trace, 2, 2, False)
                require(falls[28] < release < falls[29], "unexpected stretched bit")
                record("stretch", [falls[29] - release])

        rx = uart["tests"][n]["rx"]
        require(sorted(t["bit_ps"] for t in rx.values()) == [49020, 50000, 51020]
                and all(t["passed"] == t["frames"] for t in rx.values()), "UART cases")
        obs["uart_frame_outcomes_only"] = sum(t["passed"] for t in rx.values())
        run = can["runs"][n]
        check_hash((OUT.parent / f"can_transceiver/{n}.csv").read_bytes(), run["sha256"])
        record("can9 can164", [end - start for start, end in run["checks"]["ack_offsets_ps"]])
        capture = packed.read(n + "/events.csv")
        lin, smb = lin_smb(check_hash(capture, buses["files"][f"out/{speed}/clean/case0/events.csv"]))
        record("lin92", lin[0x92])
        record("lin61", lin[0x61])
        record("smbus", [smb])
        raw = packed.read(n + "/result.json")
        sd = json.loads(check_hash(raw, history["receipts"][f"draw/route08/trial/sd/timed/{n}/result.json"]))
        require(sd["netlist"] == NETLIST and sd["corner"] == n, "SD provenance")
        image("sd", sd["images"]["program.hex"])
        record("sd", [sd_trace(check_hash(packed.read(n + "/pins.txt"), sd["pins"]))])
        first, end = usb_tx_trace(pins(tx_zip.read(n + "/pins.csv")))
        record("usb", first)
        record("usb_end", end)
        pxx_path = OUT.parent / "census/timing/pxx1" / n
        profile = json.loads((pxx_path / "result.json").read_bytes())
        image("pxx", profile["image"])
        require(profile["sdf"] == sdf, "PXX1 view")
        raw = check_hash((pxx_path / "pins.csv").read_bytes(), profile["pins_sha256"])
        first, last = pxx_trace(pins(raw))
        record("pxx", [first])
        record("pxx_end", [last])
        if speed == "slow":
            require(device["slow_view"]["adapted"] == sdf, "device SDF")
            raw = check_hash(dev_zip.read("guest-slow/pins.csv"), device["sessions"]["guest-slow"]["sha256"])
            record(" ".join(f"device{i}" for i in range(10)), usb_device_trace(pins(raw)))


def calculate():
    actual = inputs()
    manifest = check_hash((OUT / "inputs.json").read_bytes(),
                          "afe291c431caa7f7bfa82c6f2e81232d82d4edcb57b4c35976f41411da62ba13")
    require(actual == json.loads(manifest), "input file changed")
    result = dict(base=BASE, netlist=NETLIST, clock_ns=T, **static(images()))
    check_observations(result)
    return result


def verify(candidate):
    require(candidate == json.loads(json.dumps(calculate())), "certificate differs from recalculation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate the output only")
    if parser.parse_args().write:
        REPORT.write_text(json.dumps(calculate(), indent=2, sort_keys=True) + "\n")
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(f"Verified {len(result['windows'])} intervals in {len(result['images'])} images.")
    print("SPI CRC setup at 195 ns remains empirical. USB device samples are slow-only.")


if __name__ == "__main__":
    main()
