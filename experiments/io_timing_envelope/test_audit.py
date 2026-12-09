#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read-only mutation checks for the evidence auditor; requires recorded jobs."""
import argparse
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import audit as subject


class AuditGuards(unittest.TestCase):
    def reject_text_change(self, path, transform, expected):
        read=Path.read_text
        def altered(file,*args,**kwargs):
            text=read(file,*args,**kwargs)
            return transform(text) if file==path else text
        with patch.object(Path,'read_text',altered):
            with self.assertRaisesRegex(ValueError,expected):subject.audit(RUN,REF)

    def test_raw_warning_cannot_hide_behind_empty_summary(self):
        self.reject_text_change(RUN/'control/nom_fast_1p32V_m40C/sta.log',lambda s:s+'Warning: synthetic checker control\n','Raw solver warning')

    def test_clock_relaxation_rejected(self):
        self.reject_text_change(RUN/'control/nom_fast_1p32V_m40C/effective.sdc',lambda s:s.replace('-period 50.0000','-period 60.0000'),'Unexpected effective constraint')

    def test_added_false_path_rejected(self):
        self.reject_text_change(RUN/'control/nom_fast_1p32V_m40C/effective.sdc',lambda s:s+'set_false_path -from [all_inputs]\n','Unexpected effective constraint')

    def test_network_enablement_rejected(self):
        loader=subject.load
        def altered(path):
            value=loader(path)
            if path==RUN/'control/nom_fast_1p32V_m40C/command.json':
                value[value.index('--network')+1]='bridge'
            return value
        with patch.object(subject,'load',altered):
            with self.assertRaisesRegex(ValueError,'Executed container command'):subject.audit(RUN,REF)

    def test_reference_report_change_rejected(self):
        reader=Path.read_bytes
        def altered(path):
            data=reader(path)
            return data+b'changed' if path==REF/'period-50/nom_fast_1p32V_m40C/effective.sdc' else data
        with patch.object(Path,'read_bytes',altered):
            with self.assertRaisesRegex(ValueError,'Reference observation changed'):subject.audit(RUN,REF)

    def test_endpoint_report_change_rejected(self):
        self.reject_text_change(RUN/'control/nom_fast_1p32V_m40C/endpoint-slews.rpt',lambda s:'\n'.join(s.splitlines()[1:])+'\n','Raw and split report differ')

    def test_summary_metric_change_rejected(self):
        loader=subject.load
        def altered(path):
            value=loader(path)
            if path==RUN/'result.json':
                value=copy.deepcopy(value)
                value['jobs'][0]['metrics']['timing__setup__ws__corner:nom_fast_1p32V_m40C']+=1
            return value
        with patch.object(subject,'load',altered):
            with self.assertRaisesRegex(ValueError,'Metrics differ from raw log'):subject.audit(RUN,REF)

    def test_capacitance_interval_parser(self):
        for raw,expected in [('0.02',[0.02]),('0.01-0.02',[0.01,0.02]),('1e-3-2e-3',[0.001,0.002])]:
            with self.subTest(raw=raw):self.assertEqual(subject.net_report('PORT p\n Total capacitance: '+raw+'\n')['p']['total_cap_pf'],expected)
        for raw in ('-0.01','0.02-0.01','0.01 nan','1e-3-2e-3 junk'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):subject.net_report('PORT p\n Total capacitance: '+raw+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('run',type=Path);parser.add_argument('--reference',type=Path,required=True);args=parser.parse_args()
    RUN,REF=args.run.resolve(),args.reference.resolve()
    unittest.main(argv=['test_audit'],verbosity=2)
