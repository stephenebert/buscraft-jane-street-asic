# SPDX-License-Identifier: Apache-2.0
"""Explicit-call heap observations; never initialize the SDK or touch pins.

Run only with no armed trial or time-critical work. Collection and allocation
can pause the interpreter. A completed probe is not a board qualification.
"""
import gc
import sys

MODULES = ('startup', 'loader', 'flex_host', 'routing_host', 'continuous',
           'mcp_trigger_image')


def _require_idle(quiescent):
    if quiescent is not True:
        raise ValueError('confirm no armed trial or time-critical work')
    if not hasattr(gc, 'mem_alloc') or not hasattr(gc, 'mem_free'):
        raise RuntimeError('MicroPython heap counters are required')


def snapshot(label, *, quiescent=False):
    """Observe heap before/after collection, without retaining earlier samples."""
    _require_idle(quiescent)
    if not isinstance(label, str) or not label.strip():
        raise ValueError('a checkpoint label is required')
    allocated_before = gc.mem_alloc()
    free_before = gc.mem_free()
    gc.collect()
    allocated_after = gc.mem_alloc()
    free_after = gc.mem_free()
    if any(type(value) is not int or value < 0 for value in
           (allocated_before, free_before, allocated_after, free_after)):
        raise RuntimeError('heap counters did not provide nonnegative byte counts')
    return dict(label=label, allocated_before_gc=allocated_before,
                free_before_gc=free_before, allocated_after_gc=allocated_after,
                free_after_gc=free_after)


def _import_module(name):
    return __import__(name)


def _reserve(size):
    block = bytearray(size)
    if size:
        block[0], block[-1] = 0x55, 0xaa
    return len(block)


def check(*, quiescent=False, reserve_bytes=0, board_identity=None,
          sdk_revision=None, firmware_sha256=None):
    """Import controller modules and optionally try one bounded allocation.

    Identity arguments are operator declarations. No SDK is imported or
    constructed. Run after the actual SDK has already initialized normally.
    reserve_bytes is a diagnostic choice, not an inferred memory requirement.
    """
    _require_idle(quiescent)
    if type(reserve_bytes) is not int or not 0 <= reserve_bytes <= 65536:
        raise ValueError('reserve_bytes must be an integer from 0 to 65536')
    for name, value in (('board_identity', board_identity),
                        ('sdk_revision', sdk_revision)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(name + ' must be a nonempty string or None')
    if firmware_sha256 is not None and (
            not isinstance(firmware_sha256, str) or len(firmware_sha256) != 64 or
            any(c not in '0123456789abcdef' for c in firmware_sha256)):
        raise ValueError('firmware_sha256 must be a lowercase SHA-256 or None')
    implementation = getattr(sys.implementation, 'name', None)
    report = dict(
        status='incomplete', board_qualification=False,
        implementation=implementation, version=sys.version, platform=sys.platform,
        machine=getattr(sys.implementation, '_machine', None),
        rp2_port_observed=implementation == 'micropython' and sys.platform == 'rp2',
        sdk_module_already_loaded='ttboard.demoboard' in sys.modules,
        declared_board_identity=board_identity, declared_sdk_revision=sdk_revision,
        declared_firmware_sha256=firmware_sha256,
        reserve_requested=reserve_bytes, imports=[], checkpoints=[])
    report['checkpoints'].append(snapshot('before_controller_imports', quiescent=True))
    stage = 'controller_imports'
    try:
        for name in MODULES:
            stage = name
            preloaded = name in sys.modules
            _import_module(name)
            report['imports'].append(dict(module=name, already_loaded=preloaded))
        stage = 'hash_dependencies'
        try:
            hashlib = _import_module('uhashlib')
            binascii = _import_module('ubinascii')
        except ImportError:
            hashlib = _import_module('hashlib')
            binascii = _import_module('binascii')
        # Exercise the receipt dependencies without uploading a program.
        digest = binascii.hexlify(hashlib.sha256(b'').digest()).decode()
        if digest != 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855':
            raise RuntimeError('unexpected SHA-256 result')
        report['checkpoints'].append(snapshot('after_controller_imports', quiescent=True))
        stage = 'contiguous_reserve'
        report['reserve_obtained'] = _reserve(reserve_bytes)
        report['status'] = 'completed'
    except (MemoryError, ImportError, RuntimeError) as error:
        report['status'] = 'failed'
        report['failed_stage'] = stage
        report['error_type'] = type(error).__name__
        report['error'] = str(error)
    report['checkpoints'].append(snapshot('after_probe', quiescent=True))
    return report
