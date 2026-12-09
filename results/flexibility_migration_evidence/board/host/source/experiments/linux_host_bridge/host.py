#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Explicit physical Pi4 host; no work occurs on import.

The engine is injectable for transcript tests. The real adapters use the Linux
GPIO character-device ABI, a local deadline-enforcing module, and USB CDC JSON.
"""
import argparse
import ctypes as C
import fcntl
import json
import os
from pathlib import Path
import select
import termios
import time
import tty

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
        try:
            fcntl.ioctl(self.fd, ioc(0, 'T', 0x54))
        finally:
            os.close(self.fd)


class GPIOObserver:
    def __init__(self, path):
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
        except BaseException:
            self.close()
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
        for fd in reversed(self.fds):
            os.close(fd)
        self.fds = []


class BoardSerial:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        self.original = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.sequence = int.from_bytes(os.urandom(4), 'little')
        self.buffer = b''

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
        termios.tcsetattr(self.fd, termios.TCSANOW, self.original)
        os.close(self.fd)


def check_identity(receipt, board_identity, hardware_profile="legacy-v1", engine=0):
    if (receipt.get("program_sha256") != PROGRAM_SHA256 or
        receipt.get("program_word_count") != 64 or
        receipt.get("sdk_revision") != SDK_REVISION or
        receipt.get("board_identity") != board_identity or
        receipt.get("frequency_hz") != 20_000_000 or
        receipt.get("hardware_profile") != hardware_profile or
        type(receipt.get("engine")) is not int or receipt["engine"] != engine):
        raise RuntimeError("board/program/SDK receipt does not match the reference profile")


def run(board, bridge, observer, now=time.monotonic_ns, observe_ms=250,
        board_identity="ETR revision 3.3 candidate", hardware_profile="legacy-v1", engine=0):

    """No late fixture attempt is classified as a driver failure."""
    if hardware_profile not in ("legacy-v1", "flex-v2") or type(engine) is not int or not 0 <= engine < (2 if hardware_profile == "flex-v2" else 1):
        raise ValueError("unknown hardware profile or engine")
    status_mask, running_mask = (0xe0, 0x20) if hardware_profile == "flex-v2" else (0xf0, 0x10)
    result = {"schema": 2, "hardware_profile": hardware_profile, "engine": engine, "fixture_valid": False, "observation_window_ms": observe_ms,
              "host": "Raspberry Pi 4 Model B", "transport": "native i2c1",
              "expected_i2c_hz": 83333, "mcp_output_low_offsets": [7, 15],
              "lease_ns": LEASE_NS}
    arm_requested = False
    try:
        description = board.call('describe')
        check_identity(description, board_identity, hardware_profile, engine)
        if description.get('state') != 'loaded':
            raise RuntimeError("board must be loaded before ARM")
        result['board_description'] = description
        prepared = bridge.prepare()
        result['bridge_prepared'] = prepared
        started = now()
        result['arm_request_ns'] = started
        arm_requested = True
        arm = board.call('arm')
        result['arm'] = arm
        result['arm_reply_ns'] = now()
        if arm.get('state') != 'armed' or arm.get('frequency_hz') != 20_000_000:
            raise RuntimeError("invalid board arm state/frequency")
        check_identity(arm, board_identity, hardware_profile, engine)
        if type(arm.get('status')) is not int or arm['status'] & status_mask != running_mask or arm.get('event_seen') is not False:
            raise RuntimeError("board was not cleanly running before trigger")
        if arm.get('active_limit_us') != 50_000:
            raise RuntimeError("unreviewed board arming limit")
        deadline = started + LEASE_NS
        if now() >= deadline:
            raise TimeoutError("USB arm round trip exhausted the local trigger lease")
        bridge.trigger(prepared['generation'], deadline)
        result['events'] = observer.observe(observe_ms)
        result['bridge_final'] = bridge.status()
        result['board_final'] = board.call('finish', require_event=True)
        final = result['board_final']
        state = result['bridge_final']
        check_identity(final, board_identity, hardware_profile, engine)
        if final.get('stimulus_valid') is not True or final.get('p2_high_observed') is not True:
            raise RuntimeError("missing board-local valid stimulus observation")
        if type(final.get('event_status')) is not int or final['event_status'] & status_mask != running_mask:
            raise RuntimeError("ASIC was not cleanly running at sampled stimulus")
        if final.get('state') != 'complete' or final.get('event_seen') is not True:
            raise RuntimeError("board did not independently observe stimulus")
        elapsed = final.get('event_elapsed_us')
        if type(elapsed) is not int or not 0 <= elapsed < 50_000:
            raise RuntimeError("board stimulus outside accepted arming window")
        if state['generation'] != prepared['generation'] or state['prepared'] != 1 or state['version'] != 1:
            raise RuntimeError("bridge generation or ABI changed during experiment")
        if state['other_services'] != 1 or state['other_pending']:
            raise RuntimeError("physical second interrupt was not serviced exactly once")
        if not started <= state['triggered_ns'] < deadline:
            raise RuntimeError("kernel trigger timestamp is outside lease")
        if any(type(e.get('id')) is not int or e['id'] != 1 for e in result['events']):
            raise RuntimeError("unexpected GPIO event kind")
        result['fixture_valid'] = True
        result['rising_notifications'] = sum(e['id'] == 1 for e in result['events'])
        result['interpretation'] = 'bounded physical observation; no universal latency or silicon guarantee'
    except (OSError, RuntimeError, ValueError) as exc:
        result['fixture_error'] = str(exc)
        if arm_requested:
            try:
                result['cleanup'] = board.call('close')
            except (OSError, RuntimeError, ValueError) as cleanup:
                result['cleanup_error'] = str(cleanup)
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
    parser.add_argument('--hardware-profile', choices=('legacy-v1', 'flex-v2'), default='legacy-v1')
    parser.add_argument('--engine', type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.engine < (2 if args.hardware_profile == 'flex-v2' else 1):
        parser.error('engine is outside selected hardware profile')
    model = open('/proc/device-tree/model', 'rb').read().rstrip(b'\0')
    if model != b'Raspberry Pi 4 Model B' and not model.startswith(b'Raspberry Pi 4 Model B Rev '):
        parser.error('reference host must be Raspberry Pi 4 Model B')
    configuration = preflight(args.gpiochip)
    output = open(args.result, 'x')  # Refuse overwrite before touching physical pins.
    board = bridge = observer = None
    try:
        board = BoardSerial(args.serial)
        description = board.call('describe')
        check_identity(description, args.board_identity, args.hardware_profile, args.engine)
        if description.get('state') != 'loaded':
            raise RuntimeError('board must be loaded before acquiring physical GPIO lines')
        observer = GPIOObserver(args.gpiochip)
        bridge = Bridge(args.bridge)
        result = run(board, bridge, observer, board_identity=args.board_identity, hardware_profile=args.hardware_profile, engine=args.engine)
        result['host_model'] = model.decode()
        result['kernel_release'] = os.uname().release
        result['effective_configuration'] = configuration
        json.dump(result, output, indent=2)
        output.write('\n')
    finally:
        output.close()
        if bridge is not None: bridge.close()
        if observer is not None: observer.close()
        if board is not None: board.close()
    return 0 if result['fixture_valid'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
