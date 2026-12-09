# SPDX-License-Identifier: Apache-2.0
"""Clock migration contract; original application expectations remain literal."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'demo/asic-bringup'))
import clock_profiles

BASELINE = '39baefd6d366a2acd9d109141b951e8599530738'
CORE = 'experiments/hardware_extension/rtl/flex_core.v'
CORE_SHA = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
ORIGINAL_PLAN_SHA = 'bdc2c445ea6e5b3e60e9f13d663f2cad30c617397730b595ab8776e435486a80'
SPECIALIZED_SOURCE_SHA = 'ef413f86e1536b3a9040815acf944628a3ac60b0a6a6a13ff45f0aab7c4d90de'


def clock(name):
    value = clock_profiles.profile(name)
    value.update(sensor_watchdog_units=64 * value['frequency_hz'] // 20_000_000,
                 sensor_watchdog_ns=819200, spi_half_period_ns=3200,
                 spi_half_period_clocks=64 * value['frequency_hz'] // 20_000_000,
                 uart_bit_ns=6400,
                 core=CORE if name == clock_profiles.EXPERIMENTAL else 'src/flex_core.v')
    return value


def make():
    path = ROOT / 'experiments/application_sensor_paths/plan.json'
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ORIGINAL_PLAN_SHA:
        raise ValueError('original literal application plan differs')
    original = json.loads(raw)
    return dict(schema='max31855-clock-migration-plan-v1', baseline=BASELINE,
        original_plan_sha256=ORIGINAL_PLAN_SHA, candidate_core_sha256=CORE_SHA,
        clocks=[clock(name) for name in clock_profiles.NAMES],
        sequence_rows=original['sequence_rows'], prefix_words=original['prefix_words'],
        cases=original['cases'], watchdog_hold_ns=860000,
        constant_profiles=json.loads((ROOT/'experiments/max31855/profiles.json').read_text()),
        constant_display_rows=json.loads((ROOT/'experiments/max31855_fault_display/plan.json').read_text())['actual_linux_profiles'],
        specialized_source_sha256=SPECIALIZED_SOURCE_SHA,
        limits=[
            'Matched frozen-core 20 MHz and candidate-core 40 MHz functional executions.',
            'Frames reload through the public loader only between SPI transfers; UART keeps running.',
            'Physical SPI timing, UART baud and sensor watchdog duration are preserved across clocks.',
            'Real Linux driver, buffered application, retry and cleanup paths; cached kernel and helper sources; current application, guests and wrapper freshly compiled.',
            'Synthetic fixed-contract SPI controller; chip time freezes during QEMU or IPC waits.',
            'No analog sensor, SDF, board, package or silicon measurement.'])
