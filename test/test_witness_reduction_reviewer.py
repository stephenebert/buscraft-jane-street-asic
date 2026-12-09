"""Static/materialization checks for the release adapter; never execute a DUT."""
import copy
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.witness_reduction import reviewer, reviewer_audit


class ReleaseReductionTests(unittest.TestCase):
    def test_exported_workers_and_loaded_firmware(self):
        runtime = dict(Id='sha256:' + '1' * 64, mode='existing_readonly_reviewer_container')
        with tempfile.TemporaryDirectory(prefix='reduction-unit-') as temporary:
            output = Path(temporary) / 'ordinary'
            frozen = Path(temporary)/'historical-source'
            for name in reviewer.INPUTS:
                target = frozen/name; target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT/name, target)
            name = 'tools/protocol_program.py'
            shutil.copyfile(ROOT/'results/retained-index-sources'/name, frozen/name)
            self.assertEqual(reviewer.sha(frozen/name), reviewer_audit.FROZEN[name])
            with patch.object(reviewer, 'ROOT', frozen):
                oracle = reviewer.ContainerOracle(output, runtime)
                self.assertEqual(set(oracle.manifest), set(reviewer_audit.INPUTS))
                seed = reviewer.read(ROOT / reviewer.HERE / 'plan.json')['seed']
                for variant, count in (('original', 61), ('repaired', 64)):
                    case = output / variant
                    (case / 'programs').mkdir(parents=True)
                    (case / 'raw').mkdir()
                    reviewer.save(case / 'actions.json', seed)
                    commands = oracle.commands(case, variant)
                    self.assertEqual(commands['compile'][0], '/opt/oss-cad-suite/bin/iverilog')
                    self.assertEqual(commands['simulation'][0], '/opt/oss-cad-suite/bin/vvp')
                    self.assertTrue(all(str(oracle.snapshot / 'src') in path for path in commands['compile'][-2:]))
                    subprocess.run(commands['materialize'], cwd=case, check=True, capture_output=True)
                    self.assertEqual(reviewer_audit.validate_program(case, variant)['words'], count)
                    self.assertIn('$fopen("raw/witness.csv","w")', (case / 'bench.v').read_text())
                    hex_path = case / 'programs/mcp-0.hex'
                    lines = hex_path.read_text().splitlines()
                    lines[0] = f'{int(lines[0], 16) ^ 1:04x}'
                    hex_path.write_text('\n'.join(lines) + '\n')
                    with self.assertRaisesRegex(ValueError, 'HEX differs'):
                        reviewer_audit.validate_program(case, variant)
                self.assertTrue(oracle.unchanged())
                self.assertTrue(all(p.stat().st_mode & 0o222 == 0 for p in oracle.snapshot.rglob('*')))
                self.assertEqual(oracle.execution_count, 0)
                self.assertEqual(oracle.requests, [])

    def test_unapproved_generator_rejected_before_pilot_materialization(self):
        real = reviewer.sha
        def changed(path):
            return '0' * 64 if str(path).endswith('/tools/protocol_program.py') else real(path)
        with tempfile.TemporaryDirectory() as folder, patch.object(reviewer, 'sha', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'Frozen pilot source changed'):
                reviewer.ContainerOracle(Path(folder) / 'run', {})

    def test_actual_image_identity_and_isolation_checks(self):
        with tempfile.TemporaryDirectory(prefix='reduction-runtime-unit-') as temporary:
            directory = Path(temporary)
            image = dict(Id='sha256:' + '2' * 64, Os='linux', Architecture='arm64')
            config = dict(Image=image['Id'], HostConfig=dict(NetworkMode='none', ReadonlyRootfs=True,
                Tmpfs={'/work/build': 'rw'}), Mounts=[dict(Destination=name, RW=writable) for name, writable in
                (('/work', False), ('/work/build/reviewer-output', True), ('/work/build/reviewer-output/source', False))])
            reviewer.save(directory / 'container-image.json', [image])
            reviewer.save(directory / 'container-config.json', [config])
            runtime = dict(schema='release-witness-runtime-v1', mode='existing_readonly_reviewer_container',
                **image, network='none', source_container_path='/work',
                output_container_path='/work/build/reviewer-output/result/witness-reduction',
                python_executable='/usr/local/bin/python3', image_sha256=reviewer.sha(directory / 'container-image.json'),
                config_sha256=reviewer.sha(directory / 'container-config.json'),
                tools={name: dict(path='/opt/oss-cad-suite/bin/' + name, sha256='3' * 64,
                                 resolved_path='/opt/oss-cad-suite/bin/' + name) for name in ('iverilog', 'vvp')})
            # If this unit test is run inside the image, use the actual executable bytes.
            for tool in runtime['tools'].values():
                path = Path(tool['path'])
                if path.is_file():
                    tool.update(sha256=reviewer.sha(path), resolved_path=str(path.resolve()))
            reviewer.save(directory / 'runtime.json', runtime)
            self.assertEqual(reviewer_audit.runtime_identity(directory), runtime)
            changed = copy.deepcopy(config)
            changed['Image'] = 'sha256:' + '4' * 64
            reviewer.save(directory / 'container-config.json', [changed])
            with self.assertRaisesRegex(ValueError, 'runtime identities differ'):
                reviewer_audit.runtime_identity(directory)
            for host_key, bad_value in (('NetworkMode', 'bridge'), ('ReadonlyRootfs', False)):
                changed = copy.deepcopy(config)
                changed['HostConfig'][host_key] = bad_value
                reviewer.save(directory / 'container-config.json', [changed])
                runtime['config_sha256'] = reviewer.sha(directory / 'container-config.json')
                reviewer.save(directory / 'runtime.json', runtime)
                with self.assertRaisesRegex(ValueError, 'offline/read-only'):
                    reviewer_audit.runtime_identity(directory)
            changed = copy.deepcopy(config)
            changed['Mounts'][0]['RW'] = True
            reviewer.save(directory / 'container-config.json', [changed])
            runtime['config_sha256'] = reviewer.sha(directory / 'container-config.json')
            reviewer.save(directory / 'runtime.json', runtime)
            with self.assertRaisesRegex(ValueError, 'mount permissions'):
                reviewer_audit.runtime_identity(directory)


if __name__ == '__main__':
    unittest.main()
