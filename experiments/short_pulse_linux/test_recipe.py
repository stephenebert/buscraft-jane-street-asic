# SPDX-License-Identifier: Apache-2.0
"""Recipe boundaries and immutable-input rejection, without running a DUT."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.short_pulse_linux.recipe import SCHEMA, compile_plan, normalize_recipe
from experiments.short_pulse_linux.program import firmware
from experiments.short_pulse_linux import run_recipe
from experiments.short_pulse_linux.run import program_manifest, save, sha


def example():
    return dict(schema=SCHEMA, cases=[dict(id='check', driver='complete_fix', delay_us=10,
        mode='pulse', width_us=1500, expected_notifications=1)])


class RecipeChecks(unittest.TestCase):
    def test_reject_ambiguous_or_unsupported_recipes(self):
        modifications = [
            {'delay_us':0}, {'delay_us':2000.05}, {'delay_us':0.07},
            {'delay_us':True}, {'delay_us':'NaN'}, {'delay_us':'Infinity'},
            {'width_us':0}, {'width_us':2000.05}, {'width_us':0.07},
            {'driver':'race_fix'}, {'mode':'bounce'}, {'id':'../escape'},
            {'observed_only':True}, {'expected_notifications':True},
            {'expected_notifications':-1}, {'expected_notifications':1001},
            {'anchor':'another_register'}, {'mode':'none'},
        ]
        for modification in modifications:
            with self.subTest(modification=modification):
                value=example(); value['cases'][0].update(modification)
                with self.assertRaises(ValueError): normalize_recipe(value)
        value=example(); value['cases'].append(copy.deepcopy(value['cases'][0]))
        with self.assertRaises(ValueError): normalize_recipe(value)
        value=example(); del value['cases'][0]['expected_notifications']
        with self.assertRaises(ValueError): normalize_recipe(value)
        value['cases'][0]['observed_only']=False
        with self.assertRaises(ValueError): normalize_recipe(value)
        value=example(); value['cases']=[]
        with self.assertRaises(ValueError): normalize_recipe(value)

    def test_limits_fit_and_do_not_round(self):
        for delay, width in (('0.05','0.05'), ('2000','2000')):
            value=example(); value['cases'][0].update(delay_us=delay,width_us=width)
            case=compile_plan(value)['cases'][0]
            image=firmware(case['delay_clocks'],case['pulse_width_clocks'])
            self.assertLessEqual(len(image.words),128)
            self.assertEqual(case['delay_clocks'], int(float(delay)*20))
            self.assertEqual(case['pulse_width_clocks'], int(float(width)*20))

    def test_expectations_are_not_inferred(self):
        value=example(); case=compile_plan(value)['cases'][0]
        self.assertEqual(case['expected'],{'complete_fix':{'notifications':1}})
        del value['cases'][0]['expected_notifications']; value['cases'][0]['observed_only']=True
        observed=compile_plan(value)['cases'][0]
        self.assertEqual(observed['expected'],{'complete_fix':{}})
        self.assertEqual(observed['prediction_mode'],'observed_only')
        self.assertEqual(observed['expected_first_intfa'],0)
        self.assertEqual(observed['old_placement_constraints'],{'strictly_after':'first_intfa_snapshot'})

    def test_control_modes_keep_same_real_arm_sequence(self):
        for mode in ('persistent','none'):
            value=example(); value['cases'][0]['mode']=mode; del value['cases'][0]['width_us']
            case=compile_plan(value)['cases'][0]
            self.assertEqual(case['condition'],'late')
            self.assertIsNone(case['pulse_width_clocks'])
            self.assertEqual(case['expected_falling_edges'],0)
            self.assertLessEqual(len(firmware(case['delay_clocks'],None,mode).words),128)

    def test_changed_frozen_recipe_or_catalog_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            recipe=root/'recipe.json'; plan=root/'plan.json'; programs=root/'programs.json'; freeze=root/'freeze.json'
            original=example(); compiled=compile_plan(original)
            save(recipe,original);save(plan,compiled);save(programs,program_manifest(compiled))
            manifest={'some_source.py':'frozen-source'}; binaries={'kernel':'frozen-kernel'}
            frozen=dict(schema='short-pulse-recipe-freeze-v1',execution_authorized=True,
                recipe_sha256=sha(recipe),plan_sha256=sha(plan),programs_sha256=sha(programs),
                source_manifest=manifest,input_binaries=binaries,hardware_profile='flex-v3',
                engine=1,pin_mapping=[6,4,1,7],writable_mask=4)
            save(freeze,frozen)
            args=(recipe,plan,programs,freeze,root,root/'fixture',root/'guest')
            with patch.object(run_recipe.retained,'source_manifest',return_value=manifest), \
                 patch.object(run_recipe.retained,'binary_manifest',return_value=binaries):
                run_recipe.validate_frozen_inputs(*args)
                original['cases'][0]['width_us']=1800;save(recipe,original)
                with self.assertRaisesRegex(ValueError,'differs from pre-execution freeze'):
                    run_recipe.validate_frozen_inputs(*args)
                save(recipe,example())
                catalog=json.loads(programs.read_text());catalog['cases']['check']['words'][0]^=1
                save(programs,catalog)
                with self.assertRaisesRegex(ValueError,'differs from pre-execution freeze'):
                    run_recipe.validate_frozen_inputs(*args)
                save(programs,program_manifest(compiled))
                compiled['cases'][0]['delay_clocks']+=1;save(plan,compiled)
                frozen['plan_sha256']=sha(plan);save(freeze,frozen)
                with self.assertRaisesRegex(ValueError,'plan differs from explicit recipe'):
                    run_recipe.validate_frozen_inputs(*args)


if __name__=='__main__':
    unittest.main()
