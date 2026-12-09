# SPDX-License-Identifier: Apache-2.0
"""Fresh runtime receipts must bind recipes, commands, ancestry and live tools."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import build_buscraft40_runtime as runtime
from tools import run_buscraft40_recovery as recovery


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        for name in runtime.RECIPES:
            target = self.root/'recipes'/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(runtime.ROOT/name, target)
        self.manifest = runtime.read(self.root/'recipes/demo/reviewer/runtime-manifest.json')
        versions = {name:name+' exact version' for name in ('python','cc','make','iverilog','vvp')}
        python = {p['name']:p['version'] for p in self.manifest['python_packages']}
        probe = dict(platform='Linux/aarch64', python_version=self.manifest['python']['version'],
            runtime_manifest_sha256=runtime.RECIPES['demo/reviewer/runtime-manifest.json'],
            packages=dict(self.manifest['debian']['packages'], **runtime.LINUX_PACKAGES),
            python_packages=python, suite_version=self.manifest['oss_cad_suite']['version_file'],
            tool_versions=versions, qemu_version='QEMU emulator version 7.2.22 (Debian 1:7.2+dfsg-7+deb12u18+b3)\nLicense',
            vvp_launcher_sha256=runtime.RECIPES['demo/reviewer/vvp-base-python.sh'])
        probe['installed'] = dict(schema='protocol-emulator-reviewer-installed-v4',platform='linux/arm64',
            runtime_manifest_sha256=probe['runtime_manifest_sha256'],
            oss_archive_sha256=self.manifest['oss_cad_suite']['sha256'], locked_packages=self.manifest['debian']['packages'],
            python_packages=python,tool_versions=versions,
            eeprom_vvp_launcher_sha256=probe['vvp_launcher_sha256'])
        parent, child = 'sha256:'+'1'*64, 'sha256:'+'2'*64
        self.record = dict(schema=runtime.SCHEMA,status='passed',recipes=runtime.RECIPES,fresh_install=True,
            build_directory=str(self.root),docker_endpoint='unix:///local.sock',reviewer_tag='buscraft40-reviewer:test',
            linux_tag='buscraft40-linux:test',base_reference=self.manifest['base_image']['reference'],
            reviewer_image=parent,linux_image=child,parent_image_before_linux=parent,probe=probe,commands=[])
        for name, command in runtime.build_commands(self.root,'unix:///local.sock',
                self.record['reviewer_tag'],self.record['linux_tag'],parent):
            log = self.root/(name+'-build.log')
            log.write_text('completed build\n')
            (self.root/(name+'.iid')).write_text(self.record[name+'_image']+'\n')
            self.record['commands'].append(dict(name=name,command=command,exit_code=0,
                                               log=log.name,log_sha256=runtime.sha(log)))
        base_layers = ['sha256:'+'a'*64]
        self.record['images'] = {name:dict(Id=value,Os='linux',Architecture='arm64',
            RootFS={'Type':'layers','Layers':base_layers+(['sha256:'+'b'*64] if name!='base' else [])+
                    (['sha256:'+'c'*64] if name=='linux' else [])},
            RepoDigests=['python@'+self.manifest['base_image']['index_digest']] if name=='base' else [])
            for name,value in [('base','sha256:'+'0'*64),('reviewer',parent),('linux',child)]}

    def test_complete_receipt_accepts_new_image_id(self):
        self.assertEqual(runtime.validate_record(self.record,self.root),self.record['linux_image'])
        self.assertNotEqual(self.record['linux_image'],recovery.LINUX_IMAGE)

    def test_missing_build_failed_build_or_cache_reuse_rejected(self):
        mutations = [lambda d:d['commands'].pop(),
                     lambda d:d['commands'][0].update(exit_code=1),
                     lambda d:d['commands'][0]['command'].remove('--no-cache'),
                     lambda d:d['commands'][0]['command'].remove('--pull'),
                     lambda d:d.update(fresh_install=False)]
        for mutate in mutations:
            record=copy.deepcopy(self.record);mutate(record)
            with self.subTest(record=record['commands']),self.assertRaises(ValueError):
                runtime.validate_record(record,self.root)

    def test_changed_recipe_or_log_rejected(self):
        log=self.root/'linux-build.log';log.write_text('not the original log')
        with self.assertRaisesRegex(ValueError,'log differs'):
            runtime.validate_record(self.record,self.root)
        log.write_text('completed build\n')
        path=self.root/'recipes/demo/reviewer/Dockerfile';path.write_text('FROM latest\n')
        with self.assertRaisesRegex(ValueError,'recipe differs'):
            runtime.validate_record(self.record,self.root)

    def test_unbound_image_wrong_base_or_platform_rejected(self):
        changes = [lambda d:d.update(linux_image='sha256:'+'f'*64),
                   lambda d:d['images']['base'].update(RepoDigests=[]),
                   lambda d:d['images']['linux'].update(Architecture='amd64'),
                   lambda d:d['images']['linux']['RootFS'].update(Layers=['sha256:'+'d'*64])]
        for mutate in changes:
            record=copy.deepcopy(self.record);mutate(record)
            with self.subTest(images=record['images']),self.assertRaises(ValueError):
                runtime.validate_record(record,self.root)

    def test_version_or_installed_receipt_mismatch_rejected(self):
        for key, mutation in [('packages',lambda x:x.update({'qemu-system-arm':'unqualified'})),
                              ('python_packages',lambda x:x.update({'cocotb':'1.0'})),
                              ('tool_versions',lambda x:x.update({'vvp':'different simulator'})),
                              ('installed',lambda x:x.update({'oss_archive_sha256':'f'*64}))]:
            probe=copy.deepcopy(self.record['probe']);mutation(probe[key])
            # Distinct live and installed version dictionaries are important.
            if key=='tool_versions':probe['installed']['tool_versions']=dict(self.record['probe']['tool_versions'])
            with self.subTest(key=key),self.assertRaises(ValueError):
                runtime.validate_probe(probe,self.manifest)

    def test_live_tools_are_rechecked_before_use(self):
        path=self.root/'runtime.json';path.write_bytes(runtime.encode(self.record))
        with patch.object(runtime,'local_environment',return_value={}), \
             patch.object(runtime,'inspect_image',return_value=self.record['images']['linux']), \
             patch.object(runtime,'probe_image',return_value=self.record['probe']):
            self.assertEqual(runtime.verify_receipt(path,'unix:///other-local.sock'),self.record['linux_image'])
        changed=copy.deepcopy(self.record['probe']);changed['python_version']='3.12.0'
        with patch.object(runtime,'local_environment',return_value={}), \
             patch.object(runtime,'inspect_image',return_value=self.record['images']['linux']), \
             patch.object(runtime,'probe_image',return_value=changed),self.assertRaises(ValueError):
            runtime.verify_receipt(path,'unix:///other-local.sock')

    def test_recovery_uses_the_qualified_runtime_everywhere(self):
        selected=self.record['linux_image']
        commands=dict(recovery.commands(Path('/source'),Path('/output'),Path('/inputs'),'unix:///local.sock',selected))
        self.assertIn(selected,commands['runtime'])
        self.assertIn(selected,commands['prepare'])
        self.assertIn(selected,commands['linux-and-uart'])
        self.assertIn('STALLED_RUNTIME_ID='+selected,commands['linux-and-uart'])
        self.assertNotIn(recovery.LINUX_IMAGE,commands['linux-and-uart'])


if __name__=='__main__':
    unittest.main()
