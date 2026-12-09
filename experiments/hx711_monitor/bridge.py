# SPDX-License-Identifier: Apache-2.0
"""Compile and start the public-pin bridge used by both HX711 monitor fixtures."""
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def compile_bridge(output, sources, iverilog="iverilog"):
    subprocess.run([str(iverilog), "-g2012", "-s", "hx711_monitor_bridge",
                    "-I", str(HERE.parent / "hx711_timing"), "-o", str(output),
                    *(str(p) for p in sources), str(HERE / "bridge.v")], check=True)


def sim_command(binary, folder, sensor_words, monitor_words, enabled, vvp="vvp"):
    folder = Path(folder)
    return [str(vvp), str(binary), f"+IMAGE={folder / 'firmware.hex'}", f"+WORDS={sensor_words}",
            f"+MONITOR={folder / 'monitor.hex'}", f"+MWORDS={monitor_words}",
            f"+ENABLED={int(enabled)}", f"+TRACE={folder / 'pins.csv'}", f"+ALARM={folder / 'alarm.csv'}"]
