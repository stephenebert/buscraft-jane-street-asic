#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Require the complete, passing Cocotb suites selected by test/Makefile.

This is a full-suite gate: filtered runs and skipped tests are not accepted.
The manifest is checked against the decorated test functions by the unit test.
"""
import argparse
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_hosted_workspace import xml_cases

SUITES = {
    'flex-v3': {
        'test_flex_submission': {
            'both_engines_reach_upper_half_and_final_word',
            'stopped_clock_reset_invalidates_both_programs',
            'peer_loading_pause_and_fault_do_not_change_running_trace',
        },
        'test_routing_submission': {
            'routes_permissions_and_conflict_preserve_peer',
            'stopped_clock_reset_restores_default_routes',
        },
        'test_buscraft_submission': {
            'byte_operations_and_clock_contract',
        },
    },
    'legacy-v1': {
        'test_programmable_output': {
            'uart_bytes_and_exact_spacing',
            'general_instructions_and_fetch_boundaries',
            'input_pipeline_receive_branches_and_copy',
            'pause_snapshot_host_registers_and_pin_isolation',
            'watchdog_wait_pause_refresh_disarm_and_priority',
            'loader_rejections_staging_and_memory_integrity',
            'reset_disable_clear_stop_and_pending_priority',
        },
        'test_protocol_io': {
            'uart_programs_obey_pin_framing',
            'spi_full_duplex_and_dependent_response',
            'i2c_ack_nack_read_and_stretch',
            'breakpoint_address_and_second_byte_boundary',
            'host_loader_rejection_cannot_report_routine_success',
            'swd_fault_ack_is_bounded_and_recoverable',
            'transaction_breakpoint_swd_and_watchdog',
            'swd_bad_read_parity_does_not_return_data',
        },
    },
}

# The same six public-port tests exercise both capacities with profile-specific boundaries.
SUITES["flex-sram-512"] = SUITES["flex-v3"]
SUITES["flex-quad-512"] = SUITES["flex-v3"]
SUITES["flex-quad-wide-v1"] = SUITES["flex-v3"]


def check(path, profile):
    expected = {(module, name) for module, names in SUITES[profile].items() for name in names}
    # Reuse the hosted gate's strict count, status, skip and retry handling.
    names = xml_cases(path, {name for _, name in expected})
    observed = {(case.get('classname'), case.get('name'))
                for case in ET.parse(path).getroot().iter('testcase')}
    if observed != expected:
        raise ValueError(f'{path}: test module identities differ from the {profile} manifest')
    return len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xml', type=Path)
    parser.add_argument('--profile', required=True, choices=SUITES)
    args = parser.parse_args()
    try:
        count = check(args.xml, args.profile)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f'FAIL: {error}\n')
    print(f'PASS: {args.profile}: all {count} expected tests passed; no skips or retries')


if __name__ == '__main__':
    main()
