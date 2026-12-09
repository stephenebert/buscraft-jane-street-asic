# SPDX-License-Identifier: Apache-2.0
import ast, hashlib, importlib.util
from pathlib import Path
from experiments.asic_board_loader.test_source_contract import check as manual_check
from experiments.transaction_lifetime.program import firmware
ROOT=Path(__file__).resolve().parents[2]


def check(sdk):
    report=manual_check(sdk)
    tree=ast.parse((sdk/'demoboard.py').read_text())
    definitions={n.name:n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef)}
    pwm=definitions['clock_project_PWM']
    assert [a.arg for a in pwm.args.args]==['self','freqHz','duty_u16','quiet','max_rp2040_freq']
    assert 'auto_clocking_freq' in definitions
    assert any(isinstance(n,ast.Attribute) and n.attr=='freq' for n in ast.walk(definitions['auto_clocking_freq']))
    image_path=ROOT/'demo/asic-bringup/mcp_trigger_image.py'
    spec=importlib.util.spec_from_file_location('checked_mcp_image',image_path)
    image=importlib.util.module_from_spec(spec);spec.loader.exec_module(image)
    program=firmware(dict(id='mcp',address=32,pointer=14,data_byte=1,fall_in_byte=3,output_pin=2,output_level=1))
    assert tuple(program.words)==image.WORDS
    assert hashlib.sha256(bytes(v for w in image.WORDS for v in (w>>8,w&255))).hexdigest()==image.SHA256
    report.update(pwm_api_and_frequency_property_from_source=True,
                  generated_image_matches_compiler=True,program_sha256=image.SHA256,
                  limitation='Attribute and source identity check; not full SDK execution or RP2350 emulation.')
    return report
