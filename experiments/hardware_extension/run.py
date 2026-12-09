#!/usr/bin/env python3
"""Run the isolated byte-operations candidate with preserved source snapshots."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
QUALIFIED_CORE_SHA = "ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39"
BASE_FILES = tuple("src/" + name for name in (
    "flex_core.v", "flex_loader.v", "flex_top.v", "programmable_output.v", "project.v"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def production_source_binding(root=ROOT):
    """Keep the frozen git identities separate from the adopted production core."""
    root = Path(root)
    frozen, production = {}, {}
    for relative in BASE_FILES:
        baseline = subprocess.check_output(["git", "show", BASELINE + ":" + relative], cwd=root)
        frozen[relative] = hashlib.sha256(baseline).hexdigest()
        path = root / relative
        if not path.is_file() or path.is_symlink():
            raise ValueError("production source is missing or linked: " + relative)
        production[relative] = sha(path)
        allowed = {frozen[relative]}
        if relative == "src/flex_core.v":
            allowed.add(QUALIFIED_CORE_SHA)
        if production[relative] not in allowed:
            raise ValueError("production source is neither frozen nor qualified: " + relative)
    return dict(frozen_baseline=BASELINE, frozen_rtl_hashes=frozen,
                production_rtl_hashes=production)


def polynomial_remainder(data, polynomial):
    """Whole-message GF(2) long division, independent of the RTL step state."""
    value = int.from_bytes(data, "big") << 8
    while value.bit_length() > 8:
        value ^= polynomial << (value.bit_length() - 9)
    return value


def reverse(value):
    return int(f"{value:08b}"[::-1], 2)


def oracle(data, algorithm):
    if algorithm == "sum8":
        return sum(data) % 256
    if algorithm == "crc8_smbus":
        return polynomial_remainder(data, 0x107)
    if algorithm == "crc8_maxim":
        return reverse(polynomial_remainder(bytes(map(reverse, data)), 0x131))
    raise ValueError("unknown algorithm")


def cases():
    rng = random.Random(0xB0532026)
    payloads = [("check", b"123456789")]
    payloads += [(f"zero{n}", bytes(n)) for n in (1, 2, 16)]
    payloads += [(f"ones{n}", bytes([255]) * n) for n in (1, 2, 16)]
    payloads += [(f"random{n}", bytes(rng.randrange(256) for _ in range(n)))
                 for n in (1, 2, 3, 7, 16, 31, 64, 255)]
    return [dict(id=f"{algorithm}_{name}", algorithm=algorithm,
                 payload_hex=data.hex(), length=len(data), expected=oracle(data, algorithm))
            for algorithm in ("sum8", "crc8_smbus", "crc8_maxim")
            for name, data in payloads]


def execute(argv, cwd, log):
    process = subprocess.run(list(map(str, argv)), cwd=cwd, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log.write_text(process.stdout)
    if process.returncode:
        raise RuntimeError(f"command exited {process.returncode}: {log}")
    return process.stdout


def parse_result(text, application=False):
    pattern = r"^RESULT cases=(\d+) assertions=(\d+)" + (r" peer_cycles=(\d+)$" if application else "$" )
    found = re.findall(pattern, text, re.M)
    if len(found) != 1:
        raise ValueError("missing or duplicate final result")
    result = dict(cases=int(found[0][0]), assertions=int(found[0][1]))
    if application:
        result["peer_cycles"] = int(found[0][2])
    return result


def decode_uart(samples, period=128):
    values = []
    cursor = 1
    while cursor + 10 * period < len(samples):
        if samples[cursor - 1:cursor + 1] != "10":
            cursor += 1
            continue
        if samples[cursor + period // 2] != "0":
            raise ValueError("invalid UART start bit")
        value = sum(int(samples[cursor + period + period // 2 + bit * period]) << bit
                    for bit in range(8))
        if samples[cursor + 9 * period + period // 2] != "1":
            raise ValueError("invalid UART stop bit")
        values.append(value)
        cursor += 10 * period
    if not values or set(values) != {0xA5}:
        raise ValueError("peer UART payload is not the expected repeated A5")
    return values


def firmware_images(copies, cases_path, output):
    """Generate from captured Python sources, without inherited import state."""
    package = output / "firmware-python" / "tools"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    for name in ("protocol_program.py", "hardware_profile.py"):
        source = copies[str((ROOT / "tools" / name).resolve())]
        shutil.copyfile(source, package / name)
        if sha(source) != sha(package / name):
            raise ValueError("assembler snapshot differs: " + name)
    generator = output / "firmware-generator.py"
    generator.write_text('''import json, runpy, sys
sys.path.insert(0, sys.argv[1])
helpers = runpy.run_path(sys.argv[2])
with open(sys.argv[3]) as stream:
    cases = json.load(stream)
result = dict(instruction_set=helpers["BYTE_INSTRUCTION_SET"],
              images={case["id"]: helpers["checksum_program"](case["length"], case["algorithm"])
                      for case in cases},
              uart=helpers["uart_peer"]())
print(json.dumps(result, sort_keys=True))
''')
    command = [sys.executable, "-I", str(generator), str(package.parent),
               str(copies[str((HERE / "firmware.py").resolve())]), str(cases_path)]
    generated = json.loads(execute(command, output, output / "firmware-generation.log"))
    if generated.get("instruction_set") != "byte-ops-v1" or set(generated["images"]) != {case["id"] for case in json.loads(cases_path.read_text())}:
        raise ValueError("generated instruction-set or case inventory differs")
    (output / "firmware-images.json").write_text(json.dumps(generated, indent=2) + "\n")
    evidence = dict(command=command, generator_sha256=sha(generator),
                    python_sources={str(path): sha(path) for path in sorted(package.glob("*.py"))})
    return generated, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default=shutil.which("iverilog"))
    parser.add_argument("--vvp", default=shutil.which("vvp"))
    parser.add_argument("--core", type=Path, default=HERE / "rtl/flex_core.v")
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--cell-model", type=Path, action="append", default=[])
    parser.add_argument("--clock-period-ns", type=int, choices=(25, 50), default=50)
    parser.add_argument("--application-only", action="store_true",
                        help="run the public-pin fixture only, for separate negative controls")
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error("installed --iverilog and --vvp are required")
    output = args.output.resolve()
    if output.exists():
        parser.error("output already exists; choose a fresh directory to retain previous evidence")
    output.mkdir(parents=True)
    report = dict(schema="buscraft-byte-operations-v1", status="incomplete",
                  clock_period_ns=args.clock_period_ns,
                  application_only=args.application_only, frozen_baseline=BASELINE,
                  application_kind="mapped-functional" if args.netlist else "rtl-functional",
                  limits=["No SDF, board, analog, or silicon measurement.",
                          "Functional clock scaling is not physical timing qualification.",
                          "Fixed-length SPI fixture; CS abort handling is not implemented.",
                          "Existing valid instructions are preserved; reserved encodings are reassigned.",
                          "No production RTL or qualified release is changed."])
    try:
        report.update(production_source_binding(ROOT))
        if [oracle(b"123456789", name) for name in ("sum8", "crc8_smbus", "crc8_maxim")] != [0xDD, 0xF4, 0xA1]:
            raise ValueError("independent oracle failed known check vectors")
        source_paths = [HERE / "run.py", HERE / "firmware.py", HERE / "README.md",
                        HERE / "core_tb.v", HERE / "application_tb.v", args.core.resolve(),
                        ROOT / "tools/protocol_program.py", ROOT / "tools/hardware_profile.py",
                        ROOT / "src/flex_core.v", ROOT / "src/flex_loader.v", ROOT / "src/flex_top.v"]
        if args.netlist:
            source_paths += [args.netlist.resolve()] + [path.resolve() for path in args.cell_model]
        sources = output / "sources"
        sources.mkdir()
        copies = {}
        report["source_hashes"] = {}
        for index, path in enumerate(source_paths):
            path = path.resolve()
            report["source_hashes"][str(path)] = sha(path)
            copy = sources / (f"{index:02d}-" + path.name)
            shutil.copyfile(path, copy)
            copies[str(path)] = copy
            if sha(copy) != report["source_hashes"][str(path)]:
                raise ValueError("snapshot hash mismatch")
        report["source_snapshots"] = {key: str(value) for key, value in copies.items()}
        report["tool_hashes"] = {}
        for tool in (args.iverilog, args.vvp, sys.executable):
            path = Path(tool).resolve()
            report["tool_hashes"][str(path)] = sha(path)
            native = path.parent.parent / "libexec" / path.name
            if native.is_file():
                report["tool_hashes"][str(native)] = sha(native)
        for tool in (args.iverilog, args.vvp):
            execute([tool, "-V"], output, output / (Path(tool).name + "-version.log"))
        planned = cases()
        cases_path = output / "cases.json"
        cases_path.write_text(json.dumps(planned, indent=2) + "\n")
        generated, generation = firmware_images(copies, cases_path, output)
        report["firmware_generation"] = generation
        report["instruction_set"] = generated["instruction_set"]
        calls, programs = [], {}
        for case in planned:
            name = f"{case['algorithm']}-{case['length']}.hex"
            words = generated["images"][case["id"]]
            (output / name).write_text("".join(f"{word:04x}\n" for word in words))
            programs[name] = dict(words=len(words), sha256=sha(output / name))
            payload = case["id"] + ".payload.hex"
            (output / payload).write_text("".join(f"{value:02x}\n" for value in bytes.fromhex(case["payload_hex"])))
            calls.append(f'  exercise("{case["id"]}","{name}",{len(words)},"{payload}",{case["length"]},8\'h{case["expected"]:02x});')
        uart = generated["uart"]
        (output / "uart.hex").write_text("".join(f"{word:04x}\n" for word in uart))
        programs["uart.hex"] = dict(words=len(uart), sha256=sha(output / "uart.hex"))
        report["programs"] = programs
        application = copies[str(HERE / "application_tb.v")].read_text().replace("  // GENERATED_CASES", "\n".join(calls))
        application_path = output / "application_generated.v"
        application_path.write_text(application)
        report["generated_testbench_sha256"] = sha(application_path)
        if not args.application_only:
            core_cmd = [args.iverilog, "-g2012", "-s", "byte_ops_core_tb", "-o", output / "core.vvp",
                        copies[str(args.core.resolve())], copies[str(HERE / "core_tb.v")]]
            report["core_compile_command"] = list(map(str, core_cmd))
            execute(core_cmd, output, output / "core-compile.log")
            core_log = execute([args.vvp, output / "core.vvp"], output, output / "core.log")
            report["core"] = parse_result(core_log)
        app_sources = ([copies[str(args.netlist.resolve())]] + [copies[str(path.resolve())] for path in args.cell_model]
                       if args.netlist else [copies[str(args.core.resolve())], copies[str(ROOT / "src/flex_loader.v")], copies[str(ROOT / "src/flex_top.v")]])
        app_cmd = [args.iverilog, "-g2012", "-DFUNCTIONAL", "-s", "byte_ops_application_tb",
                   f"-Pbyte_ops_application_tb.HALF_PERIOD_NS={args.clock_period_ns / 2}",
                   "-o", output / "application.vvp", application_path] + app_sources
        report["application_compile_command"] = list(map(str, app_cmd))
        execute(app_cmd, output, output / "application-compile.log")
        app_log = execute([args.vvp, output / "application.vvp", "+OUT_DIR=" + str(output)], output, output / "application.log")
        report["application"] = parse_result(app_log, application=True)
        if report["application"]["cases"] != len(planned):
            raise ValueError("application did not execute every planned case")
        with (output / "responses.csv").open() as stream:
            observed = list(csv.DictReader(stream))
        if len(observed) != len(planned):
            raise ValueError("missing or extra response observations")
        for expected, actual in zip(planned, observed):
            if actual["case"] != expected["id"] or any(int(actual[key], 16) != expected["expected"] for key in ("pin_response", "host_snapshot", "expected")):
                raise ValueError("independent response audit mismatch")
        uart_bits = (output / "uart-bits.txt").read_text().strip()
        if len(uart_bits) != report["application"]["peer_cycles"] or set(uart_bits) - {"0", "1"}:
            raise ValueError("invalid or incomplete UART sample trace")
        decoded = decode_uart(uart_bits)
        report["application"].update(independently_decoded_uart_frames=len(decoded),
                                     uart_value=0xA5, uart_period_clocks=128,
                                     uart_baud=1e9 / args.clock_period_ns / 128,
                                     sclk_period_clocks=64, sclk_hz=1e9 / args.clock_period_ns / 64,
                                     total_payload_bytes=sum(case["length"] for case in planned),
                                     per_byte_host_service=False)
        for source, expected in report["source_hashes"].items():
            if sha(Path(source)) != expected or sha(copies[source]) != expected:
                raise ValueError("source changed during execution: " + source)
        for path, expected in report["tool_hashes"].items():
            if sha(Path(path)) != expected:
                raise ValueError("tool changed during execution")
        if sha(output / "firmware-generator.py") != generation["generator_sha256"]:
            raise ValueError("firmware generator changed during execution")
        for path, expected in generation["python_sources"].items():
            if sha(Path(path)) != expected:
                raise ValueError("captured assembler changed during execution")
        for path, expected in report["production_rtl_hashes"].items():
            if sha(ROOT / path) != expected:
                raise ValueError("production source changed during execution")
        report.update(status="pass", compiled_from_snapshots=True, inputs_unchanged=True)
    except Exception as error:
        report.update(status="fail", failure=str(error))
    report["observation_hashes"] = {path.name: sha(path) for path in output.iterdir()
                                    if path.is_file() and path.suffix in (".log", ".csv", ".txt", ".json", ".hex")}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["status"].upper(), output / "report.json")
    if report["status"] != "pass":
        print(report["failure"], file=sys.stderr)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
