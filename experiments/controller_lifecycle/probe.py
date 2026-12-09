#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise interrupted uploads using the actual controller and a callback stub."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
from continuous import ContinuousLoader
from flex_host import Link
from loader import LoaderError

SOURCES = (
    'experiments/controller_lifecycle/probe.py',
    'demo/asic-bringup/continuous.py', 'demo/asic-bringup/loader.py',
    'demo/asic-bringup/clock_profiles.py',
    'demo/asic-bringup/flex_host.py', 'demo/asic-bringup/routing_host.py',
    'demo/asic-startup/startup.py',
)


class ProbeError(RuntimeError):
    pass


def require(condition, message):
    # The standalone probe must retain its acceptance checks under python -O.
    if not condition:
        raise ProbeError(message)


class OutputEnable:
    def __init__(self):
        self._value = 0
        self.writes = []

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        self.writes.append(value)
        self._value = value


class Transport:
    """Two-engine state stub; it does not model timing or the physical circuit."""
    def __init__(self, fail_at=None, failure=OSError, reject_at=None):
        self.fail_at, self.failure, self.reject_at = fail_at, failure, reject_at
        self.calls = []
        self.commit_count = 0
        self.raw = self.request = self.low = self.high = 0
        self.mem = [[0x1111], [0x2222]]
        self.running = [False, True]
        self.addr = [0, 0]
        self.word_low = [0, 0]
        self.global_actions = []
        self.tt = SimpleNamespace(
            uo_out=SimpleNamespace(value=0), uio_out=SimpleNamespace(value=0),
            uio_oe_pico=OutputEnable(),
            reset_project=lambda level: self.global_actions.append(('reset', level)),
            clock_project_stop=lambda: self.global_actions.append(('clock-stop',)),
            clk=lambda level: self.global_actions.append(('clock', level)),
            pins=SimpleNamespace(project_clk_driven_by_RP2=lambda level:
                                 self.global_actions.append(('clock-ownership', level))),
        )

    def mark(self, kind, value=None):
        self.calls.append((kind, value))
        if len(self.calls) == self.fail_at:
            raise self.failure('injected callback failure %d' % self.fail_at)

    def read(self):
        self.mark('read')
        return self.raw

    def advance(self, clocks):
        self.mark('advance', clocks)

    def write(self, value):
        self.mark('write-before', value)
        if value & 1 != self.request:
            self.request = value & 1
            engine, transport, nibble = (value >> 3) & 1, (value >> 1) & 3, value >> 4
            rejected = False
            if transport == 0:
                self.low = nibble
            elif transport == 1:
                self.high = nibble
            elif transport == 2:
                self.commit_count += 1
                byte = self.low | self.high << 4
                rejected = self.commit_count == self.reject_at
                if not rejected:
                    if nibble == 3 and byte == 0:
                        self.running[engine] = False
                    elif nibble == 3 and byte == 2:
                        self.mem[engine] = []
                    elif nibble == 3 and byte == 1:
                        self.running[engine] = True
                    elif nibble == 0:
                        self.addr[engine] = byte
                    elif nibble == 1:
                        self.word_low[engine] = byte
                    elif nibble == 2:
                        require(self.addr[engine] == len(self.mem[engine]), 'nonsequential write')
                        self.mem[engine].append(self.word_low[engine] | byte << 8)
                        self.addr[engine] += 1
            self.raw = self.request | (32 if self.running[engine] else 0) | (128 if rejected else 0)
            self.tt.uo_out.value = self.raw
        self.mark('write-after', value)


def controller(device):
    c = object.__new__(ContinuousLoader)
    c.hardware_profile, c.engine_index = 'flex-v3', 0
    c.pin_mapping, c.writable_mask = (0, 1, 2, 3), 4
    c.status_mask, c.running_mask = 0xe0, 0x20
    c.board_identity, c.commands = 'software fault-injection fixture', 0
    c.prepared, c.finished = True, False
    c.armed_at = c.event = c.monitor_error = None
    c.image = {'program_sha256': 'old-image'}
    c.tt = device.tt
    c._ownership = lambda: None
    c._routing_receipt = lambda: {'pin_mapping': list(c.pin_mapping), 'writable_mask': c.writable_mask}
    c._link = Link(device.write, device.read, device.advance)
    c.ticks_us = lambda: 0
    c.ticks_diff = lambda now, then: now - then
    return c


def reject_stale_arm(c, device):
    old_calls = len(device.calls)
    try:
        c.arm()
    except LoaderError:
        pass
    else:
        raise ProbeError('stale image permitted ARM')
    require(len(device.calls) == old_calls, 'stale ARM performed transport I/O')


def source_hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


def run_sweep():
    before = source_hashes()
    words = [0xB004, 0x1004, 0x3002]
    baseline = Transport()
    c = controller(baseline)
    receipt = c.replace(words)
    require(baseline.mem == [words, [0x2222]], 'normal upload changed the wrong memory')
    require(baseline.running == [False, True], 'normal upload changed the peer state')
    digest = hashlib.sha256(b''.join(w.to_bytes(2, 'big') for w in words)).hexdigest()
    require(receipt['program_sha256'] == digest, 'normal receipt hash differs from uploaded words')
    results = []
    for failure in (OSError, MemoryError, KeyboardInterrupt):
        for at in range(1, len(baseline.calls) + 1):
            device = Transport(at, failure)
            c = controller(device)
            try:
                c.replace(words)
            except BaseException as error:
                expected = KeyboardInterrupt if failure is KeyboardInterrupt else LoaderError
                require(isinstance(error, expected), 'unexpected upload exception: %r' % error)
            else:
                raise ProbeError('failed upload unexpectedly returned success')
            require(not c.prepared and not c._link.valid, 'partial upload left a valid session')
            require(c.image is None and c.event is None, 'partial upload retained a stale receipt')
            require(device.running[1] and device.mem[1] == [0x2222], 'failure changed the peer')
            require(device.tt.uio_oe_pico.writes == [0], 'failure did not release the Pico once')
            require(device.global_actions == [], 'failure changed global reset or clock state')
            reject_stale_arm(c, device)
            results.append(dict(
                failure=failure.__name__, callback=at, kind=baseline.calls[at - 1][0],
                passed=True, accepted_words=len(device.mem[0]),
                session_invalidated=True, stale_receipt_cleared=True,
                stale_arm_rejected_without_io=True, peer_unchanged=True,
            ))

    rejected = []
    for at in range(1, baseline.commit_count + 1):
        device = Transport(reject_at=at)
        c = controller(device)
        try:
            c.replace(words)
        except LoaderError:
            pass
        else:
            raise ProbeError('rejected upload returned success')
        require(c.prepared and c._link.valid and c.image is None,
                'completed rejection lost framing or retained an image')
        require(device.running[1] and device.mem[1] == [0x2222], 'rejection changed the peer')
        reject_stale_arm(c, device)
        # A completed ACK permits selected STOP/CLEAR and a fresh complete load.
        retry = c.replace(words)
        require(device.mem == [words, [0x2222]] and device.running == [False, True],
                'retry did not replace only the selected image')
        require(retry['program_sha256'] == digest, 'retry receipt differs from uploaded image')
        require(device.global_actions == [], 'retry changed global reset or clock state')
        rejected.append(dict(command=at, passed=True, stale_receipt_cleared=True,
                             stale_arm_rejected_without_io=True, peer_unchanged=True))

    require(before == source_hashes(), 'reviewed sources changed while the probe ran')
    return dict(
        schema='controller-lifecycle-fault-probe-v2', passed=True,
        source_revision=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        source_binding='Exact file hashes include the probe and any uncommitted changes.',
        sources=before, callback_failure_cases=results, completed_rejection_retry_cases=rejected,
        normal_upload_callbacks=len(baseline.calls), normal_upload_commands=baseline.commit_count,
        limits=[
            'CPython with deterministic callback/device stub, not board, SDK, MicroPython, RTL or silicon.',
            'Route readback and ownership are stubbed; this checks shared framing and controller failure policy.',
            'MemoryError is injected, not generated by heap exhaustion.',
            'Only a three-word selected-engine upload is swept; the peer remains a modeled live engine.',
        ],
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path, help='New JSON receipt; existing files are refused.')
    args = parser.parse_args(argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve before execution so existing observations cannot be overwritten.
    with args.output.open('x') as output:
        report = run_sweep()
        json.dump(report, output, indent=2)
        output.write('\n')
    print(json.dumps(dict(passed=True, callback_failure_cases=len(report['callback_failure_cases']),
                          completed_rejection_retry_cases=len(report['completed_rejection_retry_cases']),
                          result=str(args.output.resolve()))))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
