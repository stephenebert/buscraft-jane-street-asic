# SPDX-License-Identifier: Apache-2.0
"""Independent finite-fixture clock expectations, not board frequency evidence."""

DEFAULT = 'supported-20mhz-v1'
EXPERIMENTAL = 'experimental-40mhz-v1'
NAMES = (DEFAULT, EXPERIMENTAL)


def expected(name=DEFAULT):
    if type(name) is not str or name not in NAMES:
        raise ValueError('unknown fixture clock profile')
    frequency, active, period, watchdog, uart = ((20_000_000, 50_000, 50_000, 52_416, 128)
        if name == DEFAULT else (40_000_000, 24_000, 25_000, 26_208, 256))
    return dict(clock_profile=name, frequency_hz=frequency, active_limit_us=active,
                core_period_ps=period, watchdog_us=watchdog,
                clocks_per_us=frequency // 1_000_000, peer_uart_period_clocks=uart)


def selected_rtl(hardware_profile, declared_sources, clock_profile=DEFAULT):
    expected(clock_profile)
    if clock_profile == DEFAULT:
        return tuple(declared_sources)
    if hardware_profile != 'flex-v3':
        raise ValueError('experimental40MHz fixture requires explicit flex-v3 hardware')
    source = 'src/flex_core.v'
    if source not in declared_sources:
        raise ValueError('candidate core substitution requires the normal flex core')
    return tuple('experiments/hardware_extension/rtl/flex_core.v' if p == source else p
                 for p in declared_sources)


def check_identity(receipt, contract, active=False):
    assert type(receipt['frequency_hz']) is int and receipt['frequency_hz'] == contract['frequency_hz']
    # Old20MHz packets remain auditable; the new profile must always identify itself.
    assert receipt.get('clock_profile', DEFAULT) == contract['clock_profile']
    if active or contract['clock_profile']==EXPERIMENTAL:
        assert type(receipt['active_limit_us']) is int and receipt['active_limit_us'] == contract['active_limit_us']


def check_intervals(pins, contract):
    checked = 0
    for a, b in zip(pins, pins[1:]):
        assert b['t_ps'] > a['t_ps'] and not b['pico_oe'] & b['uio_oe']
        if a['pwm'] == b['pwm'] == 1:
            assert abs((b['edges'] - a['edges']) * contract['core_period_ps'] -
                       (b['t_ps'] - a['t_ps'])) <= contract['core_period_ps']
            checked += 1
    return checked


def check_pwm_requests(rpc, contract):
    requests = [r for r in rpc if r['request']['op'] == 'pwm']
    for item in requests:
        request = item['request']
        assert request['frequency'] == contract['frequency_hz']
        assert request['duty'] == 32768 and request['max_rp'] == 133_000_000
    return requests


def check_deadline_case(case, contract):
    before, delayed = case['before'], case['delayed']
    assert delayed['t_ps'] - before['t_ps'] >= contract['active_limit_us'] * 1_000_000
    assert delayed['t_ps'] - before['t_ps'] < contract['watchdog_us'] * 1_000_000
    assert delayed['rst_n'] == delayed['pwm'] == 1
    assert delayed['uo_out'] & 0xe0 == 0x20, 'deadline case must precede hardware fault'
    assert case['result']['state'] == 'invalid' and case['result']['event_seen'] is False
    assert 'deadline' in case['result']['error']


def check_execution(execution, sources, makefile, contract, *, expected_rtl=None):
    """Bind explicit clock receipts to the source/oscillator actually compiled."""
    name=contract['clock_profile']
    assert execution.get('clock_profile',DEFAULT)==name
    historical = 'clock_profile' not in execution
    if historical:
        assert name==DEFAULT  # Historical supported20MHz evidence.
        if expected_rtl is None:
            return
    else:
        assert execution['frequency_hz']==contract['frequency_hz']
        assert execution['core_period_ps']==contract['core_period_ps']
    rtl=expected_rtl if historical else execution['compiled_rtl_sources']
    if expected_rtl is not None:
        assert list(rtl)==list(expected_rtl), 'unexpected compiled RTL sources'
    assert len(rtl)==len(set(rtl)) and all(p in sources for p in rtl)
    half=str(contract['core_period_ps']/2000)
    oscillator_flags = [arg for line in makefile.splitlines() if line.startswith('COMPILE_ARGS')
                        for arg in line.split() if arg.startswith('-DBOARD_HALF_PERIOD_NS=')]
    assert oscillator_flags == ([] if historical else ['-DBOARD_HALF_PERIOD_NS='+half])
    source_lines = [line for line in makefile.splitlines() if line.startswith('VERILOG_SOURCES')]
    assert len(source_lines) == 1 and source_lines[0].startswith('VERILOG_SOURCES = ')
    actual=source_lines[0].split(' = ',1)[1].split()
    assert len(actual)==len(rtl) and all(a.endswith('/'+p) for a,p in zip(actual,rtl))
    if expected_rtl is not None:
        roots = {path[:-len(source)] for path, source in zip(actual, rtl)}
        assert len(roots) == 1, 'compiled inputs must belong to one source tree'
    if expected_rtl is None and name==EXPERIMENTAL:
        assert 'experiments/hardware_extension/rtl/flex_core.v' in rtl
        assert 'src/flex_core.v' not in rtl
        assert 'src/flex_loader.v' in rtl and 'src/flex_top.v' in rtl
