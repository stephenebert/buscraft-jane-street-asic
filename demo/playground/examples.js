// SPDX-License-Identifier: Apache-2.0
"use strict";
const Examples = [
  {
    title:'Catch a changed byte', byte:0x62,
    text:'Engine 0 expects 62 in hex. Flip its top bit and watch engine 0 raise the alarm while engine 1 saves the received byte.',
    pins:['Alarm','Copy'], cycles:96,
    code:`# Check input 1 on clock 0
.engine 0
OUT 0
DIRECTION 4
COUNT 8
read: WAIT_PIN 0 1
IN_BIT 1
WAIT_PIN 0 0
LOOP read
SKIP_NE 0x62
JUMP done
SET_PIN 2 1
done: PAUSE

# Independent receiver
.engine 1
WAIT_PIN 0 0
COUNT 8
read: WAIT_PIN 0 1
IN_BIT 1
WAIT_PIN 0 0
LOOP read
DATA_STORE 0
PAUSE`
  },
  {
    title:'Send on a clock edge',byte:0x96,cycles:96,pins:['TX bit'],
    text:'Engine 0 sends A5 least significant bit first. Change LOAD and run again. The peer clock reaches the engine two cycles later.',
    code:`OUT 0
DIRECTION 4
LOAD 0xA5
COUNT 8
send: EDGE_SHIFT 0 1 2
LOOP send
PAUSE`
  },
  {
    title:'Share a word',byte:0x39,cycles:32,pins:['Stored','Loaded'],
    text:'Engine 0 writes AB39 into SRAM. Engine 1 reads it on a later slot. Remove WAIT 7 to see the old value instead.',
    code:`.engine 0
OUT 0
DIRECTION 4
ACC_LOAD 0x39
RX_FROM_ACC
ACC_LOAD 0xAB
DATA_STORE 0
SET_PIN 2 1
PAUSE

.engine 1
OUT 0
DIRECTION 4
WAIT 7
DATA_LOAD 0
WORD_LOAD
SET_PIN 2 1
PAUSE`
  },
  {
    title:'Update a CRC-16',byte:0x01,cycles:96,
    text:'Read one byte, then update the reflected Modbus CRC from FFFF. The initial peer byte 01 gives 807E. Try a different byte.',
    code:`WORD_ONES
COUNT 8
bit: WAIT_PIN 0 1
IN_BIT 1
WAIT_PIN 0 0
LOOP bit
WORD_CRC16
WORD_READ
DATA_STORE 0
PAUSE`
  },
  {
    title:'Four engines at once',byte:0xd3,cycles:96,
    text:'Four programs share one clock. Try changing a wait or the transmitted word on just one engine.',
    code:[0,1,2,3].map(i=>`.engine ${i}
OUT 0
DIRECTION 4
LOAD 0x${['AA','CC','F0','96'][i]}
COUNT 8
send: SHIFT 2
WAIT ${i+3}
LOOP send
PAUSE`).join('\n\n')
  }
];
function peerInputs(byte,cycles) {
  return Array.from({length:cycles},(_,t)=>{
    const i=Math.floor((t-8)/8);
    const clock=t>=8 && t<72 && t%8<4;
    const data=i>=0 && i<8 ? (byte>>(7-i))&1 : 1;
    return 12 | (data<<1) | Number(clock);
  });
}
if(typeof module!=='undefined') module.exports={Examples,peerInputs};
