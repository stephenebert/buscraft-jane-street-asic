#!/usr/bin/env python3
"""Export the unchanged 63-word public MCP firmware for this board host."""
from pathlib import Path
import hashlib
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.mcp23017_effect_firmware import firmware
p=firmware()
assert len(p.words)==63
lines=['#ifndef MCP23017_PROGRAM_H','#define MCP23017_PROGRAM_H','#include <stdint.h>',
       '#define MP_WORD_COUNT 63u','#define MP_WATCHDOG_CYCLES 262144u',
       '#define MP_PROGRAM_SOURCE_SHA256 "'+hashlib.sha256((ROOT/'experiments/mcp23017_effect_firmware.py').read_bytes()).hexdigest()+'"']
lines+=['#define MP_PC_'+name.upper()+' '+str(pc)+'u' for name,pc in sorted(p.labels.items())]
lines+=['static const uint16_t mcp23017_program[MP_WORD_COUNT] = {']
lines+=['  '+', '.join('0x%04x'%v for v in p.words[i:i+8])+',' for i in range(0,63,8)]
lines+=['};','#endif','']
if __name__=='__main__':Path(sys.argv[1]).write_text('\n'.join(lines))
