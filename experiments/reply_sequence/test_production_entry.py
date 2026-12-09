"""Production API/CLI compatibility with qualified firmware and timing profiles."""
import hashlib
import itertools
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.reply_sequence import image, reply_sequence_program, timing_contract
from experiments.reply_sequence.program import assembled_program

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'tools/reply_sequence.py'
# Independently retained qualified image hashes, including exact newline encoding.
GOLDEN = {
    (20, 'hold_last'): (84, 'def6db4595d478483c4ff7c39a3c6e718bac6827686c7cf478eb51902aadce0e'),
    (20, 'cycle'): (86, '25aafff701620d7d3285bb9877eca1941fbf56a9766cb3426c199e7dfee51aa4'),
    (20, 'arbitrary'): (94, '4efba9710addf19804eb40e6cca2779a18038646fd03375be959ffa8d3147fef'),
    (40, 'hold_last'): (84, '0cb8a895e175771ef9e4a9110d86de42d3045ab42a2d2e6db1f453433553db3d'),
    (40, 'cycle'): (86, 'cd234ba9e0337a5448a46f3dc4e71a1e1cfa81a10b9b41bae51d0233da571457'),
    (40, 'arbitrary'): (94, 'b2b5d6dc385ef94e5657522f0b3ec978a16ee2db4fed704206f8499d1298c408'),
}


class ProductionEntryTests(unittest.TestCase):
    def cli(self, *args, cwd):
        return subprocess.run([sys.executable, '-B', str(CLI), *map(str, args)], cwd=cwd,
                              text=True, capture_output=True, timeout=10)

    def test_qualified_image_bytes_and_legacy_default(self):
        for (clock, policy), (count, digest) in GOLDEN.items():
            with self.subTest(clock=clock, policy=policy):
                kwargs = dict(clock_mhz=clock, policy=policy)
                if policy == 'arbitrary':
                    kwargs.update(frames=[0x12345678, 0xabcdef01, 0x98765432], policy='cycle')
                program = reply_sequence_program(**kwargs)
                encoded = ''.join(f'{word:04x}\n' for word in program.words).encode()
                self.assertEqual((len(program.words), hashlib.sha256(encoded).hexdigest()), (count, digest))
        self.assertEqual(assembled_program().words, reply_sequence_program(clock_mhz=20).words)
        self.assertEqual(assembled_program(watchdog=128).words, reply_sequence_program().words)

    def test_explicit_clock_contract_and_only_limit_changes(self):
        a, b = timing_contract(20), timing_contract(40)
        self.assertEqual((a['clock_period_ns'], b['clock_period_ns']), (50, 25))
        for name in ('minimum_spi_half_clocks', 'minimum_cs_setup_clocks',
                     'minimum_final_rise_hold_clocks', 'minimum_cs_high_clocks',
                     'peer_uart_period_clocks', 'watchdog_units', 'maximum_spi_half_clocks',
                     'maximum_cs_setup_clocks', 'maximum_final_rise_hold_clocks',
                     'maximum_cs_low_clocks'):
            self.assertEqual(b[name], 2 * a[name])
        self.assertEqual((b['minimum_spi_half_ns'], b['peer_uart_period_ns'], b['watchdog_ns']),
                         (3200, 6400, 819200))
        self.assertEqual((a['maximum_output_release_ns'], b['maximum_output_release_ns']), (800, 400))
        self.assertEqual(b['spi_mode'], 0)
        self.assertEqual(b['sclk_idle_level'], 0)
        self.assertEqual(b['maximum_spi_half_ns'], 12000)
        self.assertEqual(b['maximum_cs_low_ns'], 800000)
        self.assertLess(b['maximum_cs_low_ns'], b['watchdog_ns'])
        self.assertIn('pull-up required', b['undriven_so_bias'])
        self.assertIn('not universal', b['undriven_so_limit'])
        before, after = reply_sequence_program(clock_mhz=20), reply_sequence_program(clock_mhz=40)
        self.assertEqual([(i, x, y) for i, (x, y) in enumerate(zip(before.words, after.words)) if x != y],
                         [(after.labels['selected_limit'], 0xe040, 0xe080)])
        for bad in (True, 40.0, '40', 0, 24, 41):
            with self.assertRaises(ValueError): reply_sequence_program(clock_mhz=bad)

    def test_api_bounds_inputs_before_iteration_or_output(self):
        for bad in ([], [0]*4, itertools.repeat(0), [True], [-1], [1 << 32], [1.0], None):
            with self.assertRaises(ValueError): image(bad)
        with self.assertRaises(ValueError): image(policy='stop')

    def test_cli_is_relocatable_and_json_binds_actual_words(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.cli('--format', 'json', cwd=temp)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data['schema'], 'buscraft-max31855-reply-sequence-v1')
            self.assertEqual(data['clock']['frequency_hz'], 40_000_000)
            self.assertEqual(data['instruction_set'], 'byte-ops-v1')
            self.assertEqual(data['hardware_profile'], 'flex-v3')
            self.assertEqual(data['word_count'], 84)
            self.assertEqual(data['frames'], ['01941400', '01951401', 'ff5c1400'])
            self.assertEqual(data['writable_mask'], 1)
            encoded = b''.join(w.to_bytes(2, 'little') for w in data['words'])
            self.assertEqual(hashlib.sha256(encoded).hexdigest(), data['image_sha256'])
            self.assertEqual(data['image_sha256'], 'eef33615fb4e82ea2f4d4b8405b3fcca12ab5974ecf592924f8eae383819fdf1')

    def test_cli_explicit_hex_policy_and_clock(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.cli('--policy', 'cycle', '--clock-mhz', '20',
                              '0x01941400', '01951401', 'FF5C1400', cwd=temp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(hashlib.sha256(result.stdout.encode()).hexdigest(), GOLDEN[(20, 'cycle')][1])

    def test_cli_bad_input_never_creates_output(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'image.hex'
            for args in (['00000000']*4, ['1'], ['100000000'], ['gggggggg'],
                         ['--clock-mhz', '24'], ['--policy', 'overflow']):
                with self.subTest(args=args):
                    result = self.cli(*args, '--output', target, cwd=temp)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(target.exists())

    def test_minimal_source_tree_relocation(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / 'relocated source'
            (tree / 'tools').mkdir(parents=True)
            for name in ('reply_sequence.py', 'protocol_program.py', 'hardware_profile.py'):
                shutil.copyfile(ROOT / 'tools' / name, tree / 'tools' / name)
            result = subprocess.run([sys.executable, '-I', '-B', str(tree / 'tools/reply_sequence.py')],
                                    cwd=temp, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(hashlib.sha256(result.stdout.encode()).hexdigest(), GOLDEN[(40, 'hold_last')][1])

    def test_cli_preserves_existing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'image.hex'
            target.write_text('retained evidence\n')
            result = self.cli('--output', target, cwd=temp)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), 'retained evidence\n')


if __name__ == '__main__': unittest.main()
