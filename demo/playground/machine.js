// SPDX-License-Identifier: Apache-2.0
// Local teaching model. Compare against the independent Python interpreter with verify.py.
"use strict";
const Lab = (() => {
  // name, base word, argument ranges and shifts, optional trailing flags
  const table = {
    HALT:[0], TRAP:[1], OUT:[0x1000,[15]], WAIT:[0x2000,[4095]], JUMP:[0x3000,[511]],
    LOAD:[0x4000,[255]], COPY_RX:[0x4100,[1,9],1], ACC_LOAD:[0x4400,[255]],
    ACC_XOR_RX:[0x4500], ACC_ADD_RX:[0x4600], CRC_MSB:[0x4700,[255]], CRC_LSB:[0x4800,[255]],
    TX_FROM_ACC:[0x4900], RX_FROM_ACC:[0x4a00], WORD_CLEAR:[0x4b00], WORD_ONES:[0x4b01],
    WORD_LOAD:[0x4b02], WORD_READ:[0x4b03], WORD_ADD:[0x4b04], WORD_CRC16:[0x4b05],
    DATA_LOAD:[0x4c00,[511]], DATA_STORE:[0x4e00,[511]], SHIFT:[0x5000,[3],[1,2],[1,3],2],
    COUNT:[0x6000,[255]], LOOP:[0x7000,[511]], WAIT_PIN:[0x8000,[3],[1,2]],
    EDGE_SHIFT:[0x8100,[3],[1,2],[3,3]], IN_BIT:[0x9000,[3],[1,2],1],
    SKIP_NE:[0xa000,[255]], DIRECTION:[0xb000,[15]], JUMP_PIN:[0xc000,[3,6],[1,8],[511]],
    PAUSE:[0xd000], LIMIT:[0xe000,[4095]], SET_PIN:[0xf000,[3],[1,2],[1,3],1],
    RAW:[0,[65535]]
  };
  const signature = {
    OUT:'mask', WAIT:'extra clocks', JUMP:'address', LOAD:'byte', COPY_RX:'[reverse]',
    ACC_LOAD:'byte', CRC_MSB:'polynomial', CRC_LSB:'polynomial', DATA_LOAD:'address',
    DATA_STORE:'address', SHIFT:'pin [enable] [invert]', COUNT:'1…255', LOOP:'address',
    WAIT_PIN:'pin level', EDGE_SHIFT:'source level destination', IN_BIT:'pin [right]',
    SKIP_NE:'byte', DIRECTION:'mask', JUMP_PIN:'pin level address', LIMIT:'units of 256 clocks',
    SET_PIN:'pin value [enable]', RAW:'word'
  };
  const hex = (n,w=2) => n.toString(16).toUpperCase().padStart(w,'0');
  function assemble(source) {
    const programs = Array.from({length:4},()=>[]);
    const labels = programs.map(()=>new Map());
    let id = 0;
    const fail = (line,message) => { throw new Error('Line '+line+' · '+message); };
    source.split('\n').forEach((raw,i)=>{
      let line=i+1, text=raw.split(/[;#]/)[0].trim().toUpperCase();
      const engine=/^\.ENGINE\s+([0-3])$/.exec(text);
      if(engine){ id=Number(engine[1]);return; }
      const label=/^([A-Z_]\w*):/.exec(text);
      if(label){
        if(labels[id].has(label[1])) fail(line,'Repeated label '+label[1]);
        labels[id].set(label[1],programs[id].length);
        text=text.slice(label[0].length).trim();
      }
      if(!text) return;
      if(/^[^,\s]+\s*,|,\s*,|,$/.test(text)) fail(line,'Missing operand');
      const [name,...args]=text.split(/[\s,]+/);
      if(!Object.hasOwn(table,name)) fail(line,'Unknown instruction '+name);
      if(programs[id].length===512) fail(line,'Only 512 words fit on engine '+id);
      programs[id].push({name,args,line});
    });
    if(programs.every(p=>!p.length)) fail(1,'Enter a program first');
    programs.forEach((program,id)=>program.forEach(ins=>{
      const {name,args,line}=ins;
      const [base,...spec]=table[name];
      const optional=typeof spec.at(-1)==='number'?spec.pop():0;
      if(args.length<spec.length-optional || args.length>spec.length)
        fail(line,'Expected '+name+' '+(signature[name]||''));
      ins.word=base;
      spec.forEach(([max,shift=0],i)=>{
        const x=args[i]??'0';
        const branch=['JUMP','LOOP','JUMP_PIN'].includes(name) && max===511;
        const val=branch && labels[id].has(x)?labels[id].get(x):
          /^(0X[0-9A-F]+|0B[01]+|\d+)$/.test(x)?Number(x):NaN;
        if(!Number.isInteger(val)||val>max||(name==='COUNT'&&!val))
          fail(line,'Invalid '+name+' operand “'+x+'” (max '+max+')');
        ins.word |= name==='JUMP_PIN' && branch ? ((val&448)<<3)|(val&63) : val<<shift;
      });
    }));
    return programs;
  }
  const init=()=>({pc:0,pins:1,oe:0,tx:0,rx:0,acc:0,word:0,count:0,delay:0,
    watchdog:0,running:true,paused:false,done:false,fault:false,armed:false,pending:null});
  function stop(s,cause){
    s.running=s.paused=s.armed=false;
    s.oe=s.delay=s.watchdog=0;s.pending=null;
    s.done=cause==='halt';s.fault=!s.done;s.reason=cause;
  }
  function step(s,rom,input,grant,ram){
    if(!s.running) return;
    if(s.watchdog && --s.watchdog===0) return stop(s,'watchdog');
    if(s.paused) return;
    if(s.pending!==null){
      s.acc=s.pending>>8;s.rx=s.pending&255;s.pending=null;s.pc++;return;
    }
    if(s.delay){s.delay--;return;}
    const ins=rom[s.pc];
    if(!ins) return stop(s,s.pc>=512?'PC overflow':'empty address');
    const w=ins.word, n=w&4095, b=w&255, pin=w&3, bit=(input>>pin)&1, v=(w>>2)&1;
    const put=(x,p,val)=>(x&~(1<<p))|(val<<p);
    const pair=s.acc*256+s.rx;
    s.pc++;
    if(w===0) return stop(s,'halt');
    if(w>=0x1000 && w<=0x100f) s.pins=n;
    else if(w>>12===2) s.delay=n;
    else if(w>=0x3000 && w<=0x31ff) s.pc=n;
    else if(w>>8===0x40) s.tx=b;
    else if(w===0x4100) s.tx=s.rx;
    else if(w===0x4300) s.tx=parseInt(s.rx.toString(2).padStart(8,'0').split('').reverse().join(''),2);
    else if(w>>8===0x44) s.acc=b;
    else if(w===0x4500) s.acc^=s.rx;
    else if(w===0x4600) s.acc=(s.acc+s.rx)&255;
    else if(w>>8===0x47) s.acc=((s.acc<<1)&255)^((s.acc&128)?b:0);
    else if(w>>8===0x48) s.acc=(s.acc>>1)^((s.acc&1)?b:0);
    else if(w===0x4900) s.tx=s.acc;
    else if(w===0x4a00) s.rx=s.acc;
    else if(w===0x4b00) s.word=0;
    else if(w===0x4b01) s.word=65535;
    else if(w===0x4b02) s.word=pair;
    else if(w===0x4b03){s.acc=s.word>>8;s.rx=s.word&255;}
    else if(w===0x4b04) s.word=(s.word+pair)&65535;
    else if(w===0x4b05){
      s.word^=s.rx;
      for(let i=0;i<8;i++) s.word=(s.word>>1)^((s.word&1)?0xa001:0);
    }
    else if(w>=0x4c00 && w<0x5000){
      if(!grant){s.pc--;return;}
      if(w>=0x4e00) ram[w&511]=pair;
      else {s.pending=ram[w&511];s.pc--;}
    }
    else if(w>=0x5000 && w<=0x500f){
      const dst=v?'oe':'pins';
      s[dst]=put(s[dst],pin,(s.tx&1)^(n>>3));s.tx>>=1;
    }
    else if(w>=0x6001 && w<=0x60ff) s.count=b;
    else if(w>=0x7000 && w<=0x71ff){
      if(!s.count) return stop(s,'empty loop count');
      if(--s.count) s.pc=n;
    }
    else if(w>=0x8000 && w<=0x8007){if(bit!==v)s.pc--;}
    else if(w>=0x8100 && w<=0x811f){
      if(bit!==v || !s.armed){s.armed=bit!==v;s.pc--;return;}
      s.armed=false;s.pins=put(s.pins,n>>3&3,s.tx&1);s.tx>>=1;
    }
    else if(w>=0x9000 && w<=0x9007) s.rx=v?(s.rx>>1)|(bit<<7):((s.rx<<1)&255)|bit;
    else if(w>=0xa000 && w<=0xa0ff){if(s.rx!==b)s.pc++;}
    else if(w>=0xb000 && w<=0xb00f) s.oe=n;
    else if(w>>12===12){if(((input>>(n>>6&3))&1)===(n>>8&1))s.pc=(n>>9)*64+(n&63);}
    else if(w===0xd000) s.paused=true;
    else if(w>>12===14) s.watchdog=n*256;
    else if(w>=0xf000 && w<=0xf00f){const dst=(n&8)?'oe':'pins';s[dst]=put(s[dst],pin,v);}
    else stop(s,'invalid word');
  }
  function trace(rom, inputs){
    const ram=new Uint16Array(512);
    const engines=rom.map(p=>p.length?init():null);
    return inputs.map((sample,t)=>{
      const synced=t<2?15:inputs[t-2];
      return {sample,synced,states:engines.map((s,i)=>{
        if(!s)return null;
        const before=s.pc, stalled=!!s.delay;
        step(s,rom[i],synced,t%4===i,ram);
        return {...s,before,stalled};
      }),mailbox:ram[0]};
    });
  }
  return {assemble,init,step,trace,hex,table,signature};
})();
if(typeof module!=='undefined') module.exports=Lab;
