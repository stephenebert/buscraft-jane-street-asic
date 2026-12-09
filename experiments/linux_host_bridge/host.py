#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Explicit physical Pi4 host; no work occurs on import.

The engine is injectable for transcript tests. The real adapters use the Linux
GPIO character-device ABI, a local deadline-enforcing module, and USB CDC JSON.
"""
import argparse
import importlib.util
import ctypes as C
import fcntl
import json
import os
from pathlib import Path
import re
import select
import sys
import termios
import time
import tty

# One MicroPython-compatible source defines board and host timing identity.
_CLOCK_SOURCE = Path(__file__).resolve().parents[2] / 'demo/asic-bringup/clock_profiles.py'
_CLOCK_SPEC = importlib.util.spec_from_file_location('buscraft_clock_profiles', _CLOCK_SOURCE)
clock_profiles = importlib.util.module_from_spec(_CLOCK_SPEC)
_CLOCK_SPEC.loader.exec_module(clock_profiles)

_ID_SOURCE = _CLOCK_SOURCE.with_name('hardware_identity.py')
_ID_SPEC = importlib.util.spec_from_file_location('buscraft_hardware_identity', _ID_SOURCE)
hardware_identity = importlib.util.module_from_spec(_ID_SPEC)
_ID_SPEC.loader.exec_module(hardware_identity)

LEASE_NS = 20_000_000
PROGRAM_SHA256 = "fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04"
SDK_REVISION = "d485c7a9986336024e35d790568fca33be1c5665"


def ioc(direction, kind, number, size=0):
    return direction << 30 | size << 16 | ord(kind) << 8 | number


class Status(C.Structure):
    _fields_ = [("version", C.c_uint32), ("prepared", C.c_uint32),
                ("generation", C.c_uint64), ("triggered_ns", C.c_uint64),
                ("serviced_ns", C.c_uint64), ("parent_irqs", C.c_uint32),
                ("other_services", C.c_uint32), ("other_pending", C.c_uint32),
                ("parent_active", C.c_uint32)]


class Trigger(C.Structure):
    _fields_ = [("generation", C.c_uint64), ("deadline_ns", C.c_uint64)]


class ChipInfo(C.Structure):
    _fields_ = [("name", C.c_char * 32), ("label", C.c_char * 32),
                ("lines", C.c_uint32)]


class HandleRequest(C.Structure):
    _fields_ = [("lineoffsets", C.c_uint32 * 64), ("flags", C.c_uint32),
                ("default_values", C.c_uint8 * 64),
                ("consumer_label", C.c_char * 32),
                ("lines", C.c_uint32), ("fd", C.c_int)]


class EventRequest(C.Structure):
    _fields_ = [("lineoffset", C.c_uint32), ("handleflags", C.c_uint32),
                ("eventflags", C.c_uint32), ("consumer_label", C.c_char * 32),
                ("fd", C.c_int)]


class EventData(C.Structure):
    _fields_ = [("timestamp", C.c_uint64), ("id", C.c_uint32)]


def object_dict(value):
    return {name: getattr(value, name) for name, _ in value._fields_}


def structured_ioctl(fd, operation, value):
    data = bytearray(bytes(value))
    fcntl.ioctl(fd, operation, data, True)
    return type(value).from_buffer_copy(data)


def _cleanup_actions(actions, pending=None):
    """Finish every release; retain a primary error or an operator interrupt."""
    failures = []
    for action in actions:
        try:
            action()
        except BaseException as error:
            failures.append(error)
    if not failures:
        return
    first = pending if pending is not None else next(
        (error for error in failures if not isinstance(error, Exception)), failures[0])
    if hasattr(first, 'add_note'):
        for error in failures:
            if error is not first:
                first.add_note('Cleanup also failed: %s: %s' % (type(error).__name__, error))
    if pending is None:
        raise first


def close_resources(*resources, pending=None):
    """Attempt every resource close without replacing an active exception."""
    _cleanup_actions((lambda resource=resource: resource.close()
                      for resource in resources if resource is not None), pending)


class Bridge:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)

    def prepare(self):
        result = structured_ioctl(self.fd, ioc(2, 'T', 0x51, C.sizeof(Status)), Status())
        if result.version != 1 or not result.prepared:
            raise RuntimeError("bridge ABI/preparation mismatch")
        return object_dict(result)

    def trigger(self, generation, deadline_ns):
        value = Trigger(generation, deadline_ns)
        fcntl.ioctl(self.fd, ioc(1, 'T', 0x52, C.sizeof(Trigger)), bytes(value))

    def status(self):
        return object_dict(structured_ioctl(self.fd,
            ioc(2, 'T', 0x53, C.sizeof(Status)), Status()))

    def close(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            _cleanup_actions((lambda: fcntl.ioctl(fd, ioc(0, 'T', 0x54)),
                              lambda: os.close(fd)))


def gpio_timestamp_contract(kernel=None):
    """Require the documented v1 monotonic-clock ABI before opening devices."""
    kernel = os.uname() if kernel is None else kernel
    version = re.match(r'^(\d+)\.(\d+)(?:[.\-+]|$)', kernel.release)
    if (kernel.sysname != 'Linux' or version is None or
            tuple(map(int, version.groups())) < (5, 7)):
        raise RuntimeError('GPIO event timestamps require Linux 5.7 or newer; '
                           'older v1 events use CLOCK_REALTIME, not CLOCK_MONOTONIC')
    return dict(kernel_release=kernel.release, gpio_event_clock='CLOCK_MONOTONIC',
                clock_basis='Linux >= 5.7 GPIO v1 ABI; custom kernel behavior unverified')


class GPIOObserver:
    def __init__(self, path):
        self.clock_contract = gpio_timestamp_contract()
        self.fds = []
        try:
            chip = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
            self.fds.append(chip)
            info = structured_ioctl(chip, ioc(2, '\xb4', 1, C.sizeof(ChipInfo)), ChipInfo())
            if info.label != b'mcp23017' or info.lines != 16:
                raise RuntimeError("explicit gpiochip must be a 16-line MCP23017")
            # Current data sheet's output-only GPA7/GPB7. Hold these handles
            # throughout the experiment; leave both physical pins unconnected.
            outputs = HandleRequest(flags=2, lines=2, consumer_label=b'tt-output-only')
            outputs.lineoffsets[0], outputs.lineoffsets[1] = 7, 15
            outputs = structured_ioctl(chip,
                ioc(3, '\xb4', 3, C.sizeof(HandleRequest)), outputs)
            self.fds.append(outputs.fd)
            event = EventRequest(lineoffset=0, handleflags=1, eventflags=1,
                                 consumer_label=b'tt-gpa0-rising')
            event = structured_ioctl(chip,
                ioc(3, '\xb4', 4, C.sizeof(EventRequest)), event)
            self.event_fd = event.fd
            self.fds.append(event.fd)
            os.set_blocking(event.fd, False)
        except BaseException as error:
            close_resources(self, pending=error)
            raise

    def observe(self, duration_ms):
        events = []
        deadline = time.monotonic_ns() + duration_ms * 1_000_000
        while time.monotonic_ns() < deadline:
            timeout = max(0, deadline - time.monotonic_ns()) / 1e9
            if not select.select([self.event_fd], [], [], timeout)[0]:
                break
            try:
                raw = os.read(self.event_fd, C.sizeof(EventData))
            except BlockingIOError:
                continue
            if len(raw) != C.sizeof(EventData):
                raise RuntimeError("short GPIO event")
            events.append(object_dict(EventData.from_buffer_copy(raw)))
        return events

    def close(self):
        fds, self.fds = self.fds, []
        _cleanup_actions(lambda fd=fd: os.close(fd) for fd in reversed(fds))


class BoardSerial:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        self.original = None
        try:
            self.original = termios.tcgetattr(self.fd)
            tty.setraw(self.fd)
            termios.tcflush(self.fd, termios.TCIFLUSH)
            self.sequence = int.from_bytes(os.urandom(4), 'little')
            self.buffer = b''
        except BaseException as error:
            close_resources(self, pending=error)
            raise

    def call(self, op, **arguments):
        self.sequence += 1
        data = json.dumps(dict(id=self.sequence, op=op, **arguments), separators=(',', ':')).encode() + b'\n'
        deadline = time.monotonic_ns() + 2_000_000_000
        while data:
            remaining = (deadline - time.monotonic_ns()) / 1e9
            if remaining <= 0 or not select.select([], [self.fd], [], remaining)[1]:
                raise TimeoutError("board request timeout")
            try:
                written = os.write(self.fd, data)
            except BlockingIOError:
                continue
            data = data[written:]
        while b'\n' not in self.buffer:
            remaining = (deadline - time.monotonic_ns()) / 1e9
            if remaining <= 0 or not select.select([self.fd], [], [], remaining)[0]:
                raise TimeoutError("board reply timeout")
            try:
                part = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            if not part:
                raise RuntimeError("board serial closed")
            self.buffer += part
            if len(self.buffer) > 16384:
                raise RuntimeError("oversize board response")
        line, self.buffer = self.buffer.split(b'\n', 1)
        response = json.loads(line)
        if not isinstance(response, dict) or response.get('id') != self.sequence or response.get('ok') is not True:
            raise RuntimeError("board refused or mismatched response: " + repr(response))
        result = response.get('result')
        if not isinstance(result, dict):
            raise RuntimeError("board result is not an object")
        return result

    def close(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            restore = (() if self.original is None else
                       (lambda: termios.tcsetattr(fd, termios.TCSANOW, self.original),))
            _cleanup_actions(restore + (lambda: os.close(fd),))


def route_declaration(hardware_profile, pin_mapping, writable_mask):
    if hardware_profile != 'flex-v3':
        if pin_mapping is not None or writable_mask is not None:
            raise ValueError('pin declarations require flex-v3')
        return {}
    if not isinstance(pin_mapping, (tuple, list)) or len(pin_mapping) != 4 or any(type(p) is not int or not 0 <= p < 8 for p in pin_mapping):
        raise ValueError('flex-v3 requires four explicit physical UIO indices')
    if type(writable_mask) is not int or not 0 <= writable_mask <= 15 or not writable_mask & 4:
        raise ValueError('explicit ownership must permit the P2 event output')
    owned = [p for logical,p in enumerate(pin_mapping) if writable_mask & (1<<logical)]
    if len(owned) != len(set(owned)):
        raise ValueError('writable logical pins must own distinct physical pins')
    return dict(pin_mapping=list(pin_mapping), writable_mask=writable_mask)


def check_identity(receipt, board_identity, hardware_profile="legacy-v1", engine=0,
                   pin_mapping=None, writable_mask=None, clock_profile=clock_profiles.DEFAULT,
                   program_verification="ack-only"):
    check_program_verification(program_verification, hardware_profile)
    if receipt.get('program_verification', 'ack-only') != program_verification:
        raise RuntimeError('board program verification mode differs from requested mode')
    if program_verification == 'identity-readback-v1':
        if not hardware_identity.supports_identity(receipt.get('hardware_identity')):
            raise RuntimeError('missing or unsupported hardware diagnostic identity')
        for key, expected_value in (('program_word_count', 64), ('words_verified', 64),
                                    ('slots_verified', 128), ('invalid_tail_verified', 64)):
            if type(receipt.get(key)) is not int or receipt[key] != expected_value:
                raise RuntimeError('incomplete instruction readback receipt: ' + key)
    try:
        clock_profiles.validate_identity(receipt, clock_profile, allow_legacy=True)
    except ValueError as error:
        raise RuntimeError(str(error))
    routes = route_declaration(hardware_profile, pin_mapping, writable_mask)
    if hardware_profile == 'flex-v3':
        route_declaration(hardware_profile, receipt.get('pin_mapping'), receipt.get('writable_mask'))
    if any(receipt.get(key) != value for key,value in routes.items()) or (routes and type(receipt.get('writable_mask')) is not int):
        raise RuntimeError('board routing receipt differs from declared physical wiring/ownership')
    if (receipt.get("program_sha256") != PROGRAM_SHA256 or
        receipt.get("program_word_count") != 64 or
        receipt.get("sdk_revision") != SDK_REVISION or
        receipt.get("board_identity") != board_identity or
        receipt.get("hardware_profile") != hardware_profile or
        type(receipt.get("engine")) is not int or receipt["engine"] != engine):
        raise RuntimeError("board/program/SDK receipt does not match the reference profile")


def check_program_verification(mode, hardware_profile):
    if mode not in ('ack-only', 'identity-readback-v1'):
        raise ValueError('unknown program verification mode')
    if mode == 'identity-readback-v1' and hardware_profile != 'flex-v3':
        raise ValueError('instruction readback requires flex-v3 diagnostic hardware')


def run(board, bridge, observer, now=time.monotonic_ns, observe_ms=250,
        board_identity="ETR revision 3.3 candidate", hardware_profile="legacy-v1", engine=0, pin_mapping=None, writable_mask=None,
        clock_profile=clock_profiles.DEFAULT, program_verification="ack-only"):

    """No late fixture attempt is classified as a driver failure."""
    if hardware_profile not in ("legacy-v1", "flex-v2", "flex-v3") or type(engine) is not int or not 0 <= engine < (2 if hardware_profile != "legacy-v1" else 1):
        raise ValueError("unknown hardware profile or engine")
    check_program_verification(program_verification, hardware_profile)
    timing = clock_profiles.profile(clock_profile)
    if clock_profile == clock_profiles.EXPERIMENTAL and hardware_profile != 'flex-v3':
        raise ValueError('experimental 40 MHz requires the explicit flex-v3 candidate')
    routes = route_declaration(hardware_profile, pin_mapping, writable_mask)
    status_mask, running_mask = (0xe0, 0x20) if hardware_profile != "legacy-v1" else (0xf0, 0x10)
    result = {"schema": 2, "hardware_profile": hardware_profile, "engine": engine, "fixture_valid": False, "observation_window_ms": observe_ms,
              "host": "Raspberry Pi 4 Model B", "transport": "native i2c1",
              "expected_i2c_hz": 83333, "mcp_output_low_offsets": [7, 15],
              "lease_ns": LEASE_NS}
    result['program_verification'] = program_verification
    result.update(routes)
    result.update(clock_profiles.identity(clock_profile))
    result['clock_scope'] = ('experimental timing profile; physical clock/USB/IRQ latency unqualified'
                             if clock_profile == clock_profiles.EXPERIMENTAL else 'supported 20 MHz timing contract')
    result['lease_scope'] = 'trigger submission only; subsequent IRQ/I2C latency is not bounded by this lease'
    arm_requested = False
    try:
        description = board.call('describe')
        check_identity(description, board_identity, hardware_profile, engine, pin_mapping, writable_mask, clock_profile, program_verification)
        if description.get('state') != 'loaded':
            raise RuntimeError("board must be loaded before ARM")
        result['board_description'] = description
        prepared = bridge.prepare()
        result['bridge_prepared'] = prepared
        started = now()
        result['arm_request_ns'] = started
        arm_requested = True
        arm = (board.call('arm', **clock_profiles.identity(clock_profile))
               if clock_profile != clock_profiles.DEFAULT else board.call('arm'))
        result['arm'] = arm
        result['arm_reply_ns'] = now()
        if arm.get('state') != 'armed' or arm.get('frequency_hz') != timing['frequency_hz']:
            raise RuntimeError("invalid board arm state/frequency")
        check_identity(arm, board_identity, hardware_profile, engine, pin_mapping, writable_mask, clock_profile, program_verification)
        if program_verification == 'identity-readback-v1' and arm['hardware_identity'] != description['hardware_identity']:
            raise RuntimeError('hardware diagnostic identity changed after description')
        if type(arm.get('status')) is not int or arm['status'] & status_mask != running_mask or arm.get('event_seen') is not False:
            raise RuntimeError("board was not cleanly running before trigger")
        if type(arm.get('active_limit_us')) is not int or arm['active_limit_us'] != timing['active_limit_us']:
            raise RuntimeError("unreviewed board arming limit")
        deadline = started + LEASE_NS
        if now() >= deadline:
            raise TimeoutError("USB arm round trip exhausted the local trigger lease")
        bridge.trigger(prepared['generation'], deadline)
        result['observation_started_ns'] = now()
        result['events'] = observer.observe(observe_ms)
        result['observation_finished_ns'] = now()
        result['bridge_final'] = bridge.status()
        result['board_final'] = board.call('finish', require_event=True)
        final = result['board_final']
        state = result['bridge_final']
        check_identity(final, board_identity, hardware_profile, engine, pin_mapping, writable_mask, clock_profile, program_verification)
        if program_verification == 'identity-readback-v1' and final['hardware_identity'] != description['hardware_identity']:
            raise RuntimeError('hardware diagnostic identity changed after description')
        if final.get('stimulus_valid') is not True or final.get('p2_high_observed') is not True:
            raise RuntimeError("missing board-local valid stimulus observation")
        if type(final.get('event_status')) is not int or final['event_status'] & status_mask != running_mask:
            raise RuntimeError("ASIC was not cleanly running at sampled stimulus")
        if final.get('state') != 'complete' or final.get('event_seen') is not True:
            raise RuntimeError("board did not independently observe stimulus")
        elapsed = final.get('event_elapsed_us')
        if type(elapsed) is not int or not 0 <= elapsed < timing['active_limit_us']:
            raise RuntimeError("board stimulus outside accepted arming window")
        if state['generation'] != prepared['generation'] or state['prepared'] != 1 or state['version'] != 1:
            raise RuntimeError("bridge generation or ABI changed during experiment")
        if state['other_services'] != 1 or state['other_pending']:
            raise RuntimeError("physical second interrupt was not serviced exactly once")
        if not started <= state['triggered_ns'] < deadline:
            raise RuntimeError("kernel trigger timestamp is outside lease")
        if any(type(e.get('id')) is not int or e['id'] != 1 for e in result['events']):
            raise RuntimeError("unexpected GPIO event kind")
        if any(type(e.get('timestamp')) is not int or
               not state['triggered_ns'] <= e['timestamp'] <= result['observation_finished_ns']
               for e in result['events']):
            raise RuntimeError("GPIO event timestamp is outside this trial")
        result['fixture_valid'] = True
        result['rising_notifications'] = sum(e['id'] == 1 for e in result['events'])
        result['interpretation'] = 'bounded physical observation; no universal latency or silicon guarantee'
    except BaseException as exc:
        result['fixture_error'] = str(exc)
        cleanup_failure = None
        if arm_requested:
            try:
                result['cleanup'] = board.call('close')
            except BaseException as cleanup:
                result['cleanup_error'] = str(cleanup)
                cleanup_failure = cleanup
        # Interruptions and unexpected programming errors remain exceptions,
        # after attempting the same shutdown as an ordinary failed trial.
        if not isinstance(exc, (OSError, RuntimeError, ValueError)):
            raise
        if cleanup_failure is not None and not isinstance(cleanup_failure, Exception):
            raise cleanup_failure
    return result


def preflight(gpiochip, sysfs=Path('/sys/bus/gpio/devices'),
              devicetree=Path('/proc/device-tree')):
    """Bind the requested character device to this DT fixture, before pin I/O."""
    def cells(path):
        raw = path.read_bytes()
        if len(raw) % 4:
            raise RuntimeError('malformed DT cells: ' + str(path))
        return [int.from_bytes(raw[n:n+4], 'big') for n in range(0, len(raw), 4)]
    def strings(path): return path.read_bytes().rstrip(b'\0').split(b'\0')
    name = Path(gpiochip).name
    if not name.startswith('gpiochip') or not name[8:].isdigit():
        raise RuntimeError('select an explicit /dev/gpiochipN path')
    if Path(gpiochip) != Path('/dev') / name:
        raise RuntimeError('gpiochip path must be /dev/gpiochipN')
    device = (sysfs / name / 'device').resolve(strict=True)
    if device.name != '1-0020':
        raise RuntimeError('selected GPIO chip is not I2C adapter1 address0x20')
    node = (device / 'of_node').resolve(strict=True)
    controller = node.parent
    if b'microchip,mcp23017' not in strings(node / 'compatible') or cells(node / 'reg') != [32]:
        raise RuntimeError('selected MCP device tree identity mismatch')
    if b'brcm,bcm2835-i2c' not in strings(controller / 'compatible'):
        raise RuntimeError('I2C controller is not the reviewed BCM2835/2711 controller')
    if cells(controller / 'clock-frequency') != [83333]:
        raise RuntimeError('effective DT bus frequency is not83333Hz')
    bridge = devicetree / 'tt_linux_bridge'
    irq_parent = cells(node / 'interrupt-parent')
    if (len(irq_parent) != 1 or cells(node / 'interrupts') != [17, 8] or
        cells(bridge / 'interrupt-parent') != irq_parent or
        cells(bridge / 'interrupts') != [17, 8] or
        cells(bridge / 'parent-gpios') != irq_parent + [17, 1] or
        cells(bridge / 'other-gpios') != irq_parent + [27, 1]):
        raise RuntimeError('effective DT interrupt/GPIO routing does not match fixture')
    return dict(gpiochip=name, device=str(device), of_node=str(node),
                effective_dt_i2c_hz=83333, irq_gpio=17, other_gpio=27,
                note='device-tree configuration checked; physical pin timing unmeasured')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--gpiochip', required=True)
    parser.add_argument('--bridge', default='/dev/tt-linux-bridge')
    parser.add_argument('--result', required=True)
    parser.add_argument('--board-identity', required=True)
    parser.add_argument('--hardware-profile', choices=('legacy-v1', 'flex-v2', 'flex-v3'), default='legacy-v1')
    parser.add_argument('--engine', type=int, default=0)
    parser.add_argument('--program-verification', choices=('ack-only', 'identity-readback-v1'),
                        default='ack-only', help='Require hardware identity and complete stopped readback before ARM')
    parser.add_argument('--clock-profile', choices=clock_profiles.NAMES, default=clock_profiles.DEFAULT,
                        help='Explicit timing contract; 40 MHz remains experimental')
    parser.add_argument('--pin-mapping', type=lambda s: tuple(int(p) for p in s.split(',')))
    parser.add_argument('--writable-mask', type=lambda s: int(s,0))
    args = parser.parse_args()
    try: route_declaration(args.hardware_profile, args.pin_mapping, args.writable_mask)
    except ValueError as error: parser.error(str(error))
    try: check_program_verification(args.program_verification, args.hardware_profile)
    except ValueError as error: parser.error(str(error))
    if not 0 <= args.engine < (2 if args.hardware_profile != 'legacy-v1' else 1):
        parser.error('engine is outside selected hardware profile')
    if args.clock_profile == clock_profiles.EXPERIMENTAL and args.hardware_profile != 'flex-v3':
        parser.error('experimental 40 MHz requires the explicit flex-v3 candidate')
    try: clock_contract = gpio_timestamp_contract()
    except RuntimeError as error: parser.error(str(error))
    model = open('/proc/device-tree/model', 'rb').read().rstrip(b'\0')
    if model != b'Raspberry Pi 4 Model B' and not model.startswith(b'Raspberry Pi 4 Model B Rev '):
        parser.error('reference host must be Raspberry Pi 4 Model B')
    configuration = preflight(args.gpiochip)
    output = open(args.result, 'x')  # Refuse overwrite before touching physical pins.
    board = bridge = observer = None
    try:
        board = BoardSerial(args.serial)
        description = board.call('describe')
        check_identity(description, args.board_identity, args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask, args.clock_profile, args.program_verification)
        if description.get('state') != 'loaded':
            raise RuntimeError('board must be loaded before acquiring physical GPIO lines')
        observer = GPIOObserver(args.gpiochip)
        bridge = Bridge(args.bridge)
        result = run(board, bridge, observer, board_identity=args.board_identity, hardware_profile=args.hardware_profile, engine=args.engine, pin_mapping=args.pin_mapping, writable_mask=args.writable_mask, clock_profile=args.clock_profile, program_verification=args.program_verification)
        result['host_model'] = model.decode()
        result.update(clock_contract)
        result['effective_configuration'] = configuration
        json.dump(result, output, indent=2)
        output.write('\n')
    finally:
        close_resources(bridge, observer, board, output, pending=sys.exc_info()[1])
    return 0 if result['fixture_valid'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
