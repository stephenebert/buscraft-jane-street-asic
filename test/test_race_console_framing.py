# SPDX-License-Identifier: Apache-2.0
"""Keep exact printk framing separate from RPC and experimental acceptance."""
import hashlib
import unittest
from experiments.race_window import audit_console_v2 as framing


class ConsoleFramingTests(unittest.TestCase):
    def test_known_suffixes_preserve_rpc_bytes_and_record_exact_change(self):
        payload = '{"id":7,"status":0,"irq":1}'
        for prefix in ('LI_REQUEST ', 'LI_RESPONSE '):
            for suffix in framing.SUFFIXES:
                for ending in ('\n', '\r\n', ''):
                    with self.subTest(prefix=prefix, suffix=suffix, ending=ending):
                        raw = prefix + payload + suffix + ending
                        normalized, changes = framing.normalize_console(raw)
                        self.assertEqual(normalized, prefix + payload + (ending or '\n') + suffix + ending)
                        self.assertEqual(len(changes), 1)
                        self.assertEqual(changes[0]['exact_suffix'], suffix)
                        self.assertEqual(changes[0]['rpc_id'], 7)
                        self.assertEqual(changes[0]['raw_line_bytes_sha256'], hashlib.sha256(raw.encode()).hexdigest())
                        self.assertEqual(changes[0]['json_bytes_sha256'], hashlib.sha256(payload.encode()).hexdigest())

    def test_unknown_truncated_wrong_and_combined_suffixes_are_rejected(self):
        tail = framing.SCHEDULER_SUFFIX
        for suffix in ('unknown printk', tail[:-1], tail.replace('RT', 'rt'),
                       tail + ' extra', tail * 2, framing.SUFFIXES[0] + tail,
                       '{}' + tail, ' ' + tail):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, 'unrecognized trailing'):
                framing.normalize_console('LI_RESPONSE {"id":1}' + suffix + '\n')

    def test_malformed_rpc_is_never_repaired(self):
        for payload in ('{"id":', '{bad}', '[]', 'null', '{"id":1,,}'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                framing.normalize_console('LI_RESPONSE ' + payload + framing.SCHEDULER_SUFFIX + '\n')

    def test_clean_and_unrelated_lines_remain_unchanged(self):
        raw = 'LI_RESPONSE {"id":1}\r\nother diagnostic\n' + framing.SCHEDULER_SUFFIX + '\n'
        self.assertEqual(framing.normalize_console(raw), (raw, []))

    def test_fresh_adapter_must_be_declared_and_unchanged(self):
        manifest = {framing.SOURCE_KEY: framing.frozen.sha(framing.Path(framing.__file__)),
                    'experiments/race_window/audit_console.py': framing.RETAINED_SHA256}
        framing.check_freeze(manifest)
        for key in manifest:
            for mutation in (None, '0' * 64):
                changed = dict(manifest)
                if mutation is None: del changed[key]
                else: changed[key] = mutation
                with self.subTest(key=key, mutation=mutation), self.assertRaises(ValueError):
                    framing.check_freeze(changed)

    def test_retained_adapter_and_pulse_hash_contract_remain_intact(self):
        framing.check_helpers()
        from experiments.short_pulse_linux import audit_repaired
        audit_repaired.check_helpers()


if __name__ == '__main__':
    unittest.main()
