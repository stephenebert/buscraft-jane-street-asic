#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Generate unchanged Linux excerpts for the bounded Pico/native controller.

Offline only. Verify every cached upstream file before producing a fresh tree.
The output packages full corresponding inputs and their license; the original
Linux functions are not rewritten for the MCU.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from experiments.mcp23017_debugfs_source import (read_inputs, function, declaration,
    FILTER_FUNCTIONS, DEBUGFS_FUNCTIONS, SOURCES)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def generate(source_dir, license_path, output):
    payloads, license_bytes=read_inputs(Path(source_dir),Path(license_path))
    text={label:raw.decode() for label,raw in payloads.items()}
    for name in ('mcp_read','mcp23s08_irq'):
        if function(text['before_driver'],name)!=function(text['after_driver'],name):
            raise ValueError('Unexpected changed function: '+name)
    config=re.findall(r'^const struct regmap_config mcp23x17_regmap = \{.*?^\};',
                      text['after_driver'],re.M|re.S)
    required=('.val_bits = 16','.reg_stride = 2','.val_format_endian = REGMAP_ENDIAN_LITTLE',
              '.cache_type = REGCACHE_FLAT')
    if len(config)!=1 or any(item not in config[0] for item in required):
        raise ValueError('Unexpected source register-map configuration')
    declarations=re.findall(r'^#define MCP_[A-Z]+[^\n]*\n',text['after_driver'],re.M)
    for name in ('mcp23x17_defaults','mcp23x17_volatile_range','mcp23x17_volatile_table'):
        declarations.append(declaration(text['after_driver'],name))
    for variant,label in (('old','before_driver'),('fixed','after_driver')):
        for name in ('mcp23x17_precious_range','mcp23x17_precious_table'):
            declarations.append(declaration(text[label],name).replace(
                'mcp23x17_precious_','mcp23x17_'+variant+'_precious_'))
    excerpts={
        'declarations.inc':'\n'.join(declarations),
        'regmap.inc':function(text['header'],'regmap_reg_in_range')+'\n'+'\n'.join(
            function(text['regmap'],name) for name in FILTER_FUNCTIONS),
        'debugfs.inc':'\n'.join(function(text['debugfs'],name) for name in DEBUGFS_FUNCTIONS),
        'driver.inc':'\n'.join(function(text['after_driver'],name) for name in ('mcp_read','mcp23s08_irq')),
    }
    output=Path(output).resolve()
    output.mkdir(parents=True,exist_ok=False)
    (output/'upstream').mkdir()
    provenance={}
    for label,raw in payloads.items():
        revision,path,digest,filename=SOURCES[label]
        (output/'upstream'/filename).write_bytes(raw)
        provenance[label]=dict(commit=revision,source_path=path,sha256=digest,
            filename='upstream/'+filename,url=f'https://raw.githubusercontent.com/torvalds/linux/{revision}/{path}')
    for name,value in excerpts.items():
        (output/name).write_text(value)
    (output/'LICENSE.GPL-2.0').write_bytes(license_bytes)
    (output/'ATTRIBUTION.txt').write_text(
        'Generated derivative controller excerpts: GPL-2.0-only.\n'
        'Linux regmap/debugfs: GPL-2.0; Copyright 2011 Wolfson Microelectronics plc;\n'
        'Author: Mark Brown <broonie@opensource.wolfsonmicro.com>.\n'
        'Linux MCP23S08 driver: SPDX-License-Identifier: GPL-2.0-only.\n'
        'All function bodies are unchanged. Only precious-table identifiers are renamed.\n'
        'Full original source files preserve original notices. Portable cache, allocation,\n'
        'locking and HAL shims are project-authored GPL-2.0-only; this is not Linux.\n')
    sources={}
    for path in [HERE/'controller_linux.c',HERE/'controller_linux.h',
                 HERE/'controller_bringup_main.c',Path(__file__),
                 ROOT/'experiments/mcp23017_debugfs_source.py',ROOT/'experiments/mcp23x17_source.py']:
        relative=str(path.relative_to(ROOT))
        target=output/'corresponding-source'/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        raw=path.read_bytes();target.write_bytes(raw);sources[relative]=sha(raw)
    manifest=dict(schema='mcp23017-controller-excerpts-v1',status='generated',sources=provenance,
        functions=['regmap_reg_in_range']+FILTER_FUNCTIONS+DEBUGFS_FUNCTIONS+['mcp_read','mcp23s08_irq'],
        excerpts={name:sha(value.encode()) for name,value in excerpts.items()},
        source_sha256=sources,license_sha256=sha(license_bytes),unchanged_functions=True,
        full_kernel=False,hardware_tested=False,
        scope='Shared native/Pico workload; explicit flat cache, serial scheduling, bounded allocation and checked lock shims.')
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,required=True)
    parser.add_argument('--license',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    manifest=generate(args.source_dir,args.license,args.output)
    print(json.dumps(dict(status=manifest['status'],output=str(args.output.resolve()),
                          unchanged_functions=True,hardware_tested=False)))


if __name__=='__main__':
    main()
