"""Meaningful capacity/input and policy encoding regression guards."""
import itertools
import unittest
from experiments.reply_sequence.program import assembled_program, HEALTHY_FAULT_RECOVERY
from tools.protocol_program import validate_words

class SequenceInputTests(unittest.TestCase):
    def test_policy_and_worst_case_capacity(self):
        for policy, expected in (('hold_last',92),('cycle',94)):
            p=assembled_program([0x12345678,0xabcdef01,0x98765432],policy)
            self.assertEqual(expected,len(p.words))
            self.assertEqual(p.words,validate_words(p.words,'flex-v3',instruction_set='byte-ops-v1'))
        self.assertEqual(84,len(assembled_program().words))
        self.assertEqual(86,len(assembled_program(policy='cycle').words))
    def test_empty_and_oversize_rejected_before_download(self):
        for frames in ([],[0]*4,itertools.repeat(0)):
            with self.assertRaisesRegex(ValueError,'one through three'):
                assembled_program(frames)
    def test_invalid_raw_values_and_policy(self):
        for frames in ([True],[False],[1.0],[-1],[1<<32],None):
            with self.assertRaises(ValueError): assembled_program(frames)
        with self.assertRaises(ValueError): assembled_program(policy='overflow')
        for watchdog in (0,4096,True,1.2):
            with self.assertRaises(ValueError): assembled_program(watchdog=watchdog)
    def test_single_frame_policies_fit(self):
        for policy in ('hold_last','cycle'):
            self.assertLessEqual(len(assembled_program([0],policy).words),128)

if __name__=='__main__': unittest.main()
