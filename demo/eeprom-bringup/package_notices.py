#!/usr/bin/env python3
"""Extend the unchanged reviewed notice collector to all eleven bring-up targets."""
import argparse
import importlib.util
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
spec=importlib.util.spec_from_file_location('eeprom_pico_notices',ROOT/'demo/eeprom-pico/package_notices.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.TARGETS += ('eeprom_host_stopped','eeprom_measurement_recorder','eeprom_host_probe')
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build-dir',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tools-record',type=Path,default=ROOT/'build/tools/demo-tools.json')
    p.add_argument('--cache',type=Path,default=ROOT/'build/tools/firmware-notice-sources')
    a=p.parse_args();out=a.output.resolve()
    report=base.package_notices(a.build_dir.resolve(),out,a.tools_record.resolve(),a.cache.resolve())
    report['schema']='eeprom-bringup-firmware-notices-v1'
    report['collector_inputs'][str(Path(__file__).resolve().relative_to(ROOT))]=base.sha(Path(__file__))
    readme=out/'README.txt';readme.write_text(readme.read_text().replace('eight','eleven').replace('EEPROM Pico','EEPROM bring-up'))
    report['files']['README.txt']['sha256']=base.sha(readme)
    (out/'manifest.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'status':report['status'],'targets':len(report['targets']),'firmware_files':len(report['firmware']),'notice_files':len(report['files'])}))
if __name__=='__main__':main()
