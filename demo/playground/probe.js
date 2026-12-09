// SPDX-License-Identifier: Apache-2.0
// Test driver for Node. The browser files have no Node dependency.
"use strict";
const Lab=require('./machine.js');
const {Examples,peerInputs}=require('./examples.js');
const fields=Object.keys(Lab.init());
const state=s=>fields.map(k=>s[k]);
const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const words=input.map(line=>Lab.assemble(line)[0][0].word);
const traces=[];
function endOf(code,byte=0,cycles=96){
  return Lab.trace(Lab.assemble(code),peerInputs(byte,cycles)).at(-1);
}
const assert=require('node:assert/strict');
assert.equal(endOf('LOOP 0').states[0].reason,'empty loop count');
assert.equal(endOf('OUT 0\n'.repeat(512),0,513).states[0].reason,'PC overflow');
assert.equal(endOf(Examples[2].code.replace('WAIT 7','')).states[1].word,0);
const sweep=[];
for(let byte=0;byte<256;byte++){
  const [alarm,clocked,shared,crc,parallel]=Examples.map(ex=>endOf(ex.code,byte,ex.cycles));
  assert.equal(alarm.mailbox,byte);
  assert.equal(alarm.states[0].pins&4,byte===0x62?0:4);
  assert.equal(shared.states[1].word,0xab39);
  assert.ok(parallel.states.every(e=>e.paused && !e.fault));
  assert.ok(clocked.states[0].paused && clocked.states[0].tx===0);
  sweep.push(crc.mailbox);
}
for (const e of Examples) for(const byte of [e.byte,e.byte^128,0,255]){
  const rom=Lab.assemble(e.code), samples=peerInputs(byte,e.cycles);
  const history=Lab.trace(rom,samples);
  traces.push({title:e.title,byte,samples,rom:rom.map(p=>p.map(x=>x.word)),
    steps:history.map(frame=>[frame.mailbox,...frame.states.map(s=>s&&state(s))])});
}
if(Lab.assemble("SHIFT 2, 0, 1")[0][0].word!==0x500a) throw new Error('SHIFT flags');
const invalid=['SHIFT 2,,1','SET_PIN 2, ,1','JUMP_PIN 0,,1,5','JUMP,3','IN_BIT 1,','BAD 1' ,'COUNT 0','OUT 16','JUMP no_such_label','LOOP 512','RAW -1',
  'WAIT 4096','IN_BIT 4','SHIFT 0 0 2','.engine 4','x: HALT\nx: PAUSE','HALT\n'.repeat(513)];
for(const bad of invalid){
  let failed=false;
  try{Lab.assemble(bad)}catch(e){failed=e.message.startsWith('Line ')}
  if(!failed)throw new Error(bad);
}
console.log(JSON.stringify({fields,words,traces,sweep,invalid:invalid.length}));
// One deterministic starting state per encoding. The memory slot is granted.
const ram=new Uint16Array(512);
for(let word=0;word<65536;word++){
  const s={...Lab.init(),tx:205,rx:75,acc:147,word:0x101f,pins:10,oe:3,count:2,armed:true};
  ram[word&511]=0xe8f1;
  Lab.step(s,[{word}],6,true,ram);
  console.log(JSON.stringify([state(s),ram[word&511]]));
}
