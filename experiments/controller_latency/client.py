# SPDX-License-Identifier: Apache-2.0
"""Run deployed controller code; the optional wait floor is experimental only."""
import gc
import json
import socket
import sys

ROOT = sys.argv[0].rsplit('/', 3)[0]
for path in ('demo/asic-bringup', 'demo/asic-startup',
             'experiments/micropython_controller'):
    sys.path.insert(0, ROOT + '/' + path)

from continuous import ContinuousLoader
from clock_profiles import DEFAULT
from client import ContinuousBoard
from facade import Remote
from loader import SDK_REVISION


class ShorterWait(ContinuousLoader):
    """Counterfactual, not a change to the deployed controller."""
    def _advance(self, clocks):
        if self.phase == 'manual':
            return super()._advance(clocks)
        self._ownership()
        self.sleep_us(max(1, (clocks + self.clocks_per_us - 1) // self.clocks_per_us))


def run(remote, payload):
    # This historical wait-floor comparison has not been qualified at 40 MHz.
    if (payload.get('clock_profile', DEFAULT) != DEFAULT or
            type(payload.get('frequency_hz', 20_000_000)) is not int or
            payload.get('frequency_hz', 20_000_000) != 20_000_000):
        raise ValueError('controller latency experiment requires the supported 20 MHz profile')
    board = ContinuousBoard(remote)
    controller = ContinuousLoader if payload['wait_floor_us'] == 2 else ShorterWait
    reports = []

    def mark(case, stage):
        # This metadata operation consumes no simulated board time.
        return remote.call('mark', case=case, stage=stage)

    for case in payload['cases']:
        name = case['name']
        checkpoints = {}
        checkpoints['begin'] = mark(name, 'begin')
        loader = controller(
            board, board.design, board.sleep_ms, board.sleep_us, board.ticks_us,
            lambda a, b: (a-b+(1 << 29)) % (1 << 30)-(1 << 29),
            board_identity='Unix interpreter with RTL pin facade; not a physical board',
            sdk_revision=SDK_REVISION, exclusive_controls=True,
            clock_profile=DEFAULT,
            compatible_board=True, hardware_profile='flex-v3',
            design_profile='flex-v3', engine=0,
            pin_mapping=(0, 1, 2, 3), writable_mask=4)
        checkpoints['startup'] = mark(name, 'startup')
        loader.configure_pins()
        checkpoints['routes'] = mark(name, 'routes')
        peer = loader.start_peer(1, payload['uart_words'],
                                 pin_mapping=(4, 5, 6, 7), writable_mask=1)
        checkpoints['peer'] = mark(name, 'peer')
        loaded = loader.replace(case['words'])
        checkpoints['upload'] = mark(name, 'upload')
        result = dict(name=name, loaded=loaded, peer=peer,
                      interpretation=case['interpretation'])
        if case['arm']:
            if payload['host_wait_us']:
                board.sleep_us(payload['host_wait_us'])
            checkpoints['host_ready'] = mark(name, 'host_ready')
            result['arm'] = loader.arm()
            checkpoints['armed'] = mark(name, 'armed')
            remote.call('launch_bus', delay_us=1000)
            result['event'] = loader.monitor()
            assert result['event']['event_seen'], result['event']
            checkpoints['event'] = mark(name, 'event')
            result['finish'] = loader.finish()
        else:
            # Upload-only size probes do not claim firmware behavior.
            board.sleep_us(150)
            checkpoints['peer_observed'] = mark(name, 'peer_observed')
            loader.close()
        checkpoints['closed'] = mark(name, 'closed')
        result['checkpoints'] = checkpoints
        reports.append(result)
    gc.collect()
    memory = dict(allocated=gc.mem_alloc(), free=gc.mem_free()) if hasattr(gc, 'mem_free') else None
    remote.call('finish', report=dict(cases=reports,
                implementation=sys.implementation.name, version=sys.version,
                memory_after_gc=memory))


if __name__ == '__main__':
    with open(sys.argv[2]) as stream:
        payload = json.load(stream)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect(socket.getaddrinfo('127.0.0.1', int(sys.argv[1]),
                 socket.AF_INET, socket.SOCK_STREAM)[0][-1])
    try:
        run(Remote(sock.makefile('rwb', 0)), payload)
    finally:
        sock.close()
