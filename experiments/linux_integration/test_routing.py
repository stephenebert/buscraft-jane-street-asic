# SPDX-License-Identifier: Apache-2.0
"""Regression for the simulator's physical ownership check, without RTL I/O."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from experiments.linux_integration import bench


class PhysicalOwnership(unittest.TestCase):
    def test_cross_bank_outputs_and_unowned_former_bank_pin(self):
        for engine,physical_event in ((0,5),(1,1)):
            dut=SimpleNamespace(**{p:SimpleNamespace(value=0) for p in ('clk','rst_n','ena','ui_in','uio_in','uo_out','uio_out','uio_oe')})
            sim=bench.Simulation(dut,Path('.'),hardware_profile='flex-v3',engine=engine)
            dut.uio_oe.value=dut.uio_out.value=1<<physical_event
            with patch.object(bench,'now',return_value=0):
                sim.settle()
                self.assertEqual(sim.gpa0,1)
                # This unassigned pin was permitted by the inherited bank mask.
                dut.uio_oe.value|=1<<(engine*4+1)
                with self.assertRaisesRegex(AssertionError,'outside declared physical output ownership'):
                    sim.settle()


if __name__=='__main__':unittest.main()
