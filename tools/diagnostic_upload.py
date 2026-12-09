# SPDX-License-Identifier: Apache-2.0
"""Typed, opt-in upload verification for the hardware-diagnostic candidate."""
from collections.abc import Mapping

from tools.hardware_profile import QUAD, WIDE, profile
from tools.program_upload import default_upload_profile, supports_identity, upload_program
from tools.protocol_program import BASE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET, supports_instruction_set


_INFER_PROFILE = object()


def upload_verified_program(engine, program, *, hardware_profile=_INFER_PROFILE,
                            hardware_instruction_set=BASE_INSTRUCTION_SET,
                            allow_terminal_pause=False):
    """Apply the existing ISA/image checks, then identify and read back all slots.

    No automatic START or fallback is provided. The caller still declares the
    clock, routes and board wiring; circuit identity does not measure them.
    """
    if hardware_profile is _INFER_PROFILE:
        hardware_profile = default_upload_profile(engine)
    elif hardware_profile is None:
        raise ValueError('diagnostic uploads require the configurable-pin hardware profile')
    capabilities = profile(hardware_profile)
    if not capabilities['configurable_pins']:
        raise ValueError('diagnostic uploads require the configurable-pin hardware profile')
    capacity = capabilities['program_words']
    replace = getattr(engine, 'replace_verified', None)
    if not callable(replace):
        raise ValueError('target must provide replace_verified(words)')

    class VerifiedTransport:
        def replace(self, words):
            return replace(words)

    target = VerifiedTransport()
    target.identify = getattr(engine, 'identify', None)
    target.hardware_profile = getattr(engine, 'hardware_profile', hardware_profile)
    result = upload_program(target, program, hardware_profile=hardware_profile,
                            hardware_instruction_set=hardware_instruction_set,
                            allow_terminal_pause=allow_terminal_pause)
    actual = result['transport_receipt']
    identity = actual.get('identity')
    if (not isinstance(identity, Mapping) or not supports_identity(
            dict(identity), require_edge=supports_instruction_set(hardware_instruction_set, EDGE_INSTRUCTION_SET),
            program_words=capacity, quad=hardware_profile in (QUAD, WIDE), wide=hardware_profile == WIDE)
            or ('hardware_identity' in result and result['hardware_identity'] != identity)
            or type(actual.get('words_verified')) is not int
            or actual['words_verified'] != result['words_requested']
            or type(actual.get('slots_verified')) is not int
            or actual['slots_verified'] != capacity
            or type(actual.get('invalid_tail_verified')) is not int
            or actual['invalid_tail_verified'] != capacity - result['words_requested']):
        raise RuntimeError('transport did not confirm complete hardware readback')
    result['schema'] = 'buscraft-diagnostic-upload-v1'
    result['capability_source'] = 'hardware identity and stopped-engine instruction readback'
    result['hardware_identity'] = dict(identity)
    return result
