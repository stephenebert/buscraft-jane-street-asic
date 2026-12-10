// SPDX-License-Identifier: Apache-2.0
"use strict";
const $ = id => document.getElementById(id);
let frames=[], signals=[], program, preset;
const hex=Lab.hex;
const box=$('source');
function numbers(){
  $('lines').textContent=box.value.split('\n').map((_,i)=>i+1).join('\n');
  $('lines').scrollTop=box.scrollTop;
}
function renderScope(){
  const width=Math.max(300,$('wave').clientWidth-24), left=width<500?91:118, span=width-left-14;
  const step=span/frames.length, row=39, bottom=signals.length*row+13;
  const path=(d,color,dash='')=>'<path d="'+d+'" stroke="'+color+'" stroke-width="1.7" fill="none" '+dash+'/>';
  let svg='<svg role="img" aria-label="Digital pin levels over clock cycles" viewBox="0 0 '+width+' '+(bottom+31)+'" style="font:12px ui-monospace,monospace">';
  for(let i=0;i<=8;i++){
    const x=left+span*i/8;
    svg+='<path d="M'+x+' 7 V'+bottom+'" stroke="#e4eaed"/>';
    if(i%(width<500?2:1)===0)svg+='<text x="'+x+'" y="'+(bottom+18)+'" fill="#526777" text-anchor="middle">'+Math.round(i*frames.length/8)+'</text>';
  }
  svg+='<text x="4" y="'+(bottom+18)+'" fill="#526777">Cycles</text>';
  signals.forEach((s,i)=>{
    const y=18+i*row;
    svg+='<text x="4" y="'+(y+13)+'" fill="#27475b">'+s.name+'</text>';
    let d='',prior;
    frames.forEach((f,j)=>{
      const v=s.value(f);
      const level=v===null?y+9:v?y:y+18;
      if(j===0) d='M'+left+' '+level;
      if(v!==prior && j>0){
        svg+=path(d+'H'+(left+j*step),prior===null?'#98a9b3':s.color,prior===null?'stroke-dasharray="3 3"':'');
        d='M'+(left+j*step)+' '+(prior===null?y+9:prior?y:y+18)+'V'+level;
      }
      prior=v;
    });
    svg+=path(d+'H'+(left+span),prior===null?'#98a9b3':s.color,prior===null?'stroke-dasharray="3 3"':'');
  });
  $('wave').innerHTML=svg+'<path id="marker" stroke="#ce6526" stroke-width="2" d="M0 5 V'+bottom+'"/></svg>';
  const mark=$('marker');
  mark.dataset.left=left;
  mark.dataset.step=step;
  const target=$('wave').firstElementChild;
  function choose(e){
    const rect=target.getBoundingClientRect();
    cursor(Math.floor(((e.clientX-rect.left)*width/rect.width-left)/step));
  }
  target.onpointerdown=e=>{target.setPointerCapture(e.pointerId);choose(e)};
  target.onpointermove=e=>{if(target.hasPointerCapture(e.pointerId))choose(e)};
}
function cursor(t){
  if(!frames.length)return;
  t=Math.max(0,Math.min(t,frames.length-1));
  const f=frames[t], mark=$('marker');
  mark.setAttribute('transform','translate('+(+mark.dataset.left+(t+0.5)*mark.dataset.step)+',0)');
  $('cursor').value=t;
  $('time').value='#'+t+', '+(t*20).toLocaleString('en-US')+' ns';
  $('first').disabled=$('prev').disabled=t===0;
  $('next').disabled=$('last').disabled=t===frames.length-1;
  $('registers').replaceChildren();
  f.states.forEach((s,i)=>{
    if(!s)return;
    const tr=document.createElement('tr');
    const status=s.reason||(s.paused?'Paused':s.pending!==null?'Loading':s.delay?'Delay':'Running');
    ['E'+i,s.fault?'—':hex(s.pc,3),hex(s.tx),hex(s.rx),hex(s.acc),hex(s.word,4),status].forEach((text,j)=>{
      const cell=document.createElement('td');cell.textContent=text;
      if(j===6&&s.fault)cell.className='fault';
      tr.appendChild(cell);
    });
    $('registers').appendChild(tr);
  });
  $('summary').textContent=signals.slice(2).map(s=>s.name+' = '+(s.value(f)??'Z')).join(', ')||'Inputs only';
  $('mail').textContent='SRAM[0]  '+hex(f.mailbox,4);
}
function run(){
  try{
    if(!/^[a-fA-F0-9]{1,2}$/.test($('byte').value)) throw new Error('Enter one hexadecimal byte, 00 through FF.');
    const value=parseInt($('byte').value,16);
    const cycles=Number($('cycles').value);
    program=Lab.assemble(box.value);
    frames=Lab.trace(program,peerInputs(value,cycles));
    signals=[{name:'Clock (pin 0)',color:'#4778b4',value:f=>f.sample&1},
      {name:'Data (pin 1)',color:'#4778b4',value:f=>f.sample>>1&1}];
    const original=preset.code===box.value;
    program.forEach((p,i)=>{
      if(!p.length)return;
      for(let pin=0;pin<4;pin++){
        if(!frames.some(f=>f.states[i].oe&(1<<pin)))continue;
        const label=original && pin===2 && preset.pins?.[i];
        signals.push({name:label||'E'+i+' pin '+pin,color:label==='Alarm'?'#c55225':'#047c6c',
          value:f=>(f.states[i].oe>>pin)&1?(f.states[i].pins>>pin)&1:null});
      }
    });
    $('words').textContent=program.map((p,i)=>p.length?'Engine '+i+'  /  '+p.length+' of 512 words\n'+p.map(v=>hex(v.word,4)).join(' '):'').filter(Boolean).join('\n\n');
    $('size').textContent=program.flat().length+' words, '+program.filter(p=>p.length).length+' active';
    $('cursor').max=cycles-1;
    $('error').hidden=true;
    renderScope();
    cursor(cycles-1);
  }catch(err){
    $('error').hidden=false;$('error').textContent=err.message;
    $('size').textContent='Check program';
    $('registers').replaceChildren();
    for(const id of ['words','summary','mail','wave','time'])$(id).textContent='';
    frames=[];
  }
}
function load(){
  preset=Examples[+$('example').value];
  box.value=preset.code;
  box.scrollTop=0;
  $('description').textContent=preset.text;
  $('byte').value=hex(preset.byte);
  $('cycles').value=preset.cycles;
  numbers();run();
}
Examples.forEach((ex,i)=>$('example').add(new Option(ex.title,String(i))));
Object.keys(Lab.table).forEach(op=>{
  const item=document.createElement('code'),detail=document.createElement('span');
  detail.textContent=' '+(Lab.signature[op]||'');item.textContent=op;item.appendChild(detail);$('isa').appendChild(item);
});
$('example').onchange=load;$('reset').onclick=load;$('run').onclick=run;
$('byte').onchange=run;$('cycles').onchange=run;
$('flip').onclick=()=>{
  if(!/^[a-fA-F0-9]{1,2}$/.test($('byte').value))return run();
  $('byte').value=hex(parseInt($('byte').value,16)^128);run();
};
$('first').onclick=()=>cursor(0);$('last').onclick=()=>cursor(frames.length-1);
$('prev').onclick=()=>cursor(+$('cursor').value-1);$('next').onclick=()=>cursor(+$('cursor').value+1);
$('cursor').oninput=()=>cursor(+$('cursor').value);
box.oninput=()=>{numbers();$('size').textContent='Edited. Run to update'};
box.onscroll=numbers;
box.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();run()}};
window.addEventListener('resize',()=>{if(frames.length){renderScope();cursor(+$('cursor').value)}});
load();
