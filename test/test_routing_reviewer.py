# SPDX-License-Identifier: Apache-2.0
"""Routing recipe evidence rejection controls; synthetic rows are not RTL evidence."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from demo.reviewer import routing
from experiments.recipe_preflight import audit, runner, routing_bench
from tools.qualify_trigger import validate_child_report


class RoutingRecipeEvidence(unittest.TestCase):
    def test_raw_pin_map_is_checked_against_external_request(self):
        for engine, mapping in routing.RECIPE_ROUTES.items():
            physical = lambda n: sum(((n >> i) & 1) << pin for i, pin in enumerate(mapping))
            row = dict(t_ps=0, sda=1, scl=1, event=0, irq_n=1, stimulus_drive=11,
                output_mask=4, output_value=0, ui_in=engine << 3, uio_in=physical(11),
                uo_out=32, uio_out=0, uio_oe=physical(4), rst_n=1, ena=1, host=0)
            self.assertEqual(audit.public_rows([row], 'flex-v3', engine, mapping, 4), set())
            for bad in (dict(uio_oe=4 << (engine*4)), dict(uio_in=11 << (engine*4))):
                with self.subTest(engine=engine, bad=bad), self.assertRaises(ValueError):
                    audit.public_rows([dict(row, **bad)], 'flex-v3', engine, mapping, 4)
            with self.assertRaises(ValueError):
                audit.public_rows([row], 'flex-v3', engine, list(reversed(mapping)), 4)
            # A drive outside this route is observable even when aliases look right.
            extra = next(pin for pin in range(8) if pin not in mapping)
            self.assertIn('undeclared_pin_ownership', audit.public_rows(
                [dict(row, uio_oe=physical(4) | (1 << extra))], 'flex-v3', engine, mapping, 4))

    def test_bad_route_contract_never_creates_evidence_or_launches_simulator(self):
        recipe = dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)
        for mapping, mask in (([0,1,2,2], 4), ([0,1,2,3], 0), ([0,1,2,8],4), ([True,1,2,3],4)):
            with self.subTest(mapping=mapping, mask=mask), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / 'never'
                with patch.object(runner.subprocess, 'run') as process:
                    with self.assertRaises(ValueError):
                        runner.qualify(recipe, target, hardware_profile='flex-v3', pin_mapping=mapping, writable_mask=mask)
                    process.assert_not_called()
                self.assertFalse(target.exists())

    def test_routed_wrapper_prefix_is_bound_separately_from_fixed_bank(self):
        for engine in (0,1):
            bench = routing_bench.make_bench([], {}, engine, routing.RECIPE_ROUTES[engine], 4)
            prefix = bench.split('$display("MATRIX_COMPLETE")')[0]
            self.assertEqual(hashlib.sha256(prefix.encode()).hexdigest(), audit.ROUTING_BENCH_PREFIX_SHA256[engine])
            self.assertNotEqual(audit.ROUTING_BENCH_PREFIX_SHA256[engine], audit.FLEX_BENCH_PREFIX_SHA256[engine])
            self.assertIn('route0 readback', prefix)
            self.assertNotIn('dut.', bench)

    def test_child_route_substitution_is_rejected(self):
        route = dict(pin_mapping=[6,1,4,3], writable_mask=4)
        report = dict(hardware_profile='flex-v3', engine=0, status='qualified', **route)
        validate_child_report(report, 'flex-v3', 0, 'qualified', **route)
        for bad in (dict(pin_mapping=[0,1,2,3]), dict(writable_mask=15), dict(hardware_profile='flex-v2')):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                validate_child_report(dict(report, **bad), 'flex-v3', 0, 'qualified', **route)

    def test_chapters_select_routing_and_declare_both_recipe_maps(self):
        commands = routing.commands(Path('/work/build/reviewer-output/result'))
        self.assertEqual(tuple(commands), routing.CHAPTERS)
        self.assertEqual(len(commands), 8)
        for engine, pins in routing.RECIPE_ROUTES.items():
            command = commands['recipe-engine'+str(engine)]
            self.assertEqual(command[command.index('--pin-mapping')+1], ','.join(map(str,pins)))
            self.assertEqual(command[command.index('--writable-mask')+1], '4')
        for name in ('host','isa','timing'):
            self.assertEqual(commands[name][-2:], ['--hardware-profile','flex-v3'] if name == 'timing' else ['--vvp','/opt/oss-cad-suite/bin/vvp'])
            self.assertIn('flex-v3', commands[name])


if __name__ == '__main__':
    unittest.main()
