#!/usr/bin/env python3
"""Export the unchanged 58-word EEPROM program for the new Pico fixture."""
import hashlib
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.eeprom_breakpoint import firmware

def main():
    program=firmware()
    assert len(program.words)==58
    lines=['/* Generated from the unchanged EEPROM experiment. */',
           '#ifndef EEPROM_PROGRAM_H', '#define EEPROM_PROGRAM_H', '#include <stdint.h>',
           '#define EP_WORD_COUNT 58u', '#define EP_WATCHDOG_CYCLES 262144u',
           '#define EP_PROGRAM_SOURCE_SHA256 "'+hashlib.sha256((ROOT/'experiments/eeprom_breakpoint.py').read_bytes()).hexdigest()+'"']
    lines += ['#define EP_PC_'+name.upper()+' '+str(pc)+'u' for name,pc in sorted(program.labels.items())]
    lines += ['static const uint16_t eeprom_program[EP_WORD_COUNT] = {']
    lines += ['    '+', '.join('0x%04x'%w for w in program.words[i:i+8])+',' for i in range(0,58,8)]
    lines += ['};', '#endif', '']
    out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True);out.write_text('\n'.join(lines))
if __name__=='__main__': main()
