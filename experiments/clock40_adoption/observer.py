# SPDX-License-Identifier: Apache-2.0
"""Adapt the hash-pinned wire observer to declared clocks, never to outcomes.

The historical observer remains unchanged. Only clock constants, the already
reviewed startup mask and the requested edge set change in this derived copy.
All I2C bytes, firmware, IRQ effects and UART transitions are still decoded.
"""
import hashlib
from pathlib import Path
import re
from experiments.short_pulse_linux import audit as base, startup_adapter as startup


def clock_observation(value, period_ps):
    base.require(type(period_ps) is int and period_ps in (25000, 50000), 'unknown clock period')
    base.require(type(value) is dict and type(value.get('rises')) is int and value['rises'] > 100,
                 'missing observed clock edges')
    base.require(value.get('minimum_period_ps') == value.get('maximum_period_ps') == period_ps,
                 'actual clock edge cadence differs')
    base.require(value['last_ps'] - value['first_ps'] == (value['rises'] - 1)*period_ps,
                 'clock observation contains a missing interval')


def bus_phase(obs, period_ps, phase_ns):
    """SCL changes are recorded 2 ps after the chosen DUT clock edge."""
    rows = obs['pin_rows']
    changes = [b['t_ps'] for a,b in zip(rows, rows[1:])
               if a['scl'] != b['scl'] and a['rst_n'] == b['rst_n'] == 1]
    base.require(len(changes) > 16, 'missing SCL edges for phase check')
    expected = (int(phase_ns*1000) - period_ps//2) % period_ps
    first = obs['clock_observation']['first_ps']
    base.require(all((stamp-first-2) % period_ps == expected for stamp in changes),
                 'actual I2C stimulus phase differs from declaration')


def observer(clock_hz, phase_ns):
    base.require(type(clock_hz) is int and clock_hz in (20000000, 40000000), 'unknown clock')
    period = 1000000000000//clock_hz
    base.require(phase_ns in (0, period/2000), 'unknown phase')
    path = Path(base.__file__)
    base.require(base.sha(path) == startup.ORIGINAL_SHA256, 'historical observer changed')
    code = path.read_text()

    def replace(old, new):
        nonlocal code
        base.require(code.count(old) == 1, 'observer anchor changed: '+old)
        code = code.replace(old, new, 1)

    replace(startup.OLD_ASSERTION, startup.NEW_ASSERTION)
    replace("    for edge, _ in events: require(int(edge) == 1, 'not requested rising edge'); event_mask |= 1 << int(edge)",
            "    for edge, _ in events: require(int(edge) in spec['allowed_event_ids'], 'not requested edge'); event_mask |= 1 << int(edge)")
    # Fix the independently decoded UART duration before replacing core clocks.
    replace("period = 128 * 50000; payload", "period = 6400000; payload")
    base.require(len(re.findall(r'\b50000\b', code)) == 3, 'core clock anchors changed')
    code = re.sub(r'\b50000\b', str(period), code)
    replace("meta['uart_bit_period_clocks'] == 128", "meta['uart_bit_period_clocks'] == "+str(6400000//period))
    replace("obs['bus_half_period_clocks'] == 100", "obs['bus_half_period_clocks'] == "+str(5000000//period))
    replace("meta['query_quantum_clocks'] == 100", "meta['query_quantum_clocks'] == "+str(5000000//period))
    replace("and qc == 100,", "and qc == "+str(5000000//period)+",")
    replace("obs['phase_ns'] == 0,", "obs['phase_ns'] == "+repr(phase_ns)+",")
    namespace = {'__name__': 'clock_adoption_observer', '__file__': str(path)}
    exec(compile(code, str(Path(__file__))+'::clock-and-edge-adaptation', 'exec'), namespace)
    observe = namespace['audit_observations']

    def checked(obs, variant, spec, console, isolated):
        clock_observation(obs['clock_observation'], period)
        clock_observation(isolated['clock_observation'], period)
        base.require(isolated['core_period_ps'] == period, 'reference clock differs')
        bus_phase(obs, period, phase_ns)
        return observe(obs, variant, spec, console, isolated)
    return checked, hashlib.sha256(code.encode()).hexdigest()
