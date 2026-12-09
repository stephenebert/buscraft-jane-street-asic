(()=>{'use strict';
const payload=JSON.parse(document.getElementById('walkthrough-data').textContent),data=payload.evidence,chapters=payload.chapters,el=id=>document.getElementById(id),old=data.selected.old,fixed=data.selected.fixed;
let position=0,playing=false,lastTick=null,frame=null,currentChapter=-1;
const scenes=['problem','candidates','wire','results','stale','evidence'];
const format=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
const byte=v=>'0x'+v.toString(16).toUpperCase().padStart(2,'0');
el('faithful-byte').textContent=byte(old.candidates.read_clears_irq.response);
el('mock-byte').textContent=byte(old.candidates.nonclearing_mock.response);
el('problem-result').textContent='Recorded old-driver outcome: '+old.final.delivered+' notifications delivered.';
el('old-count').textContent=old.final.delivered;el('fixed-count').textContent=fixed.final.delivered;
el('old-result').textContent='IRQ after dump: '+(old.final.after_dump_irq?'pending':'clear')+'. The diagnostic read consumes the event first.';
el('fixed-result').textContent='IRQ after dump: '+(fixed.final.after_dump_irq?'pending':'clear')+'. Normal service delivers the event and clears IRQ.';
el('stale-reason').textContent='Recorded reason: '+data.stale.reason+'.';
el('case-count').textContent=data.cases;el('check-count').textContent=data.acceptance_checks;el('word-count').textContent=data.program_words;
el('latency').textContent=(old.latency_cycles*1e9/data.clock_hz)+' ns';
chapters.forEach((chapter,index)=>{const button=document.createElement('button');button.type='button';button.textContent=(index+1)+'. '+chapter.title;button.addEventListener('click',()=>{stop();position=chapter.start;draw()});el('chapters').append(button)});
const milestones=[['Proposal held',old.proposal_cycle],['Choice authorized',old.grant_cycle],['Byte launched',old.launch_cycle],['Last data-bit fall',old.boundary_cycle],['IRQ clear',old.clear_cycle]];
milestones.forEach(([label,cycle])=>{const span=document.createElement('span');span.textContent=label+' · '+cycle.toLocaleString();el('wire-events').append(span)});
const ns='http://www.w3.org/2000/svg',svg=el('waveform');
function node(tag,attrs,text){const value=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([k,v])=>value.setAttribute(k,String(v)));if(text!==undefined)value.textContent=text;svg.append(value);return value}
const start=old.proposal_cycle-80,end=old.clear_cycle+110,left=70,width=870,x=cycle=>left+(cycle-start)*width/(end-start);
for(let i=0;i<5;i++){const cycle=Math.round(start+(end-start)*i/4);node('line',{x1:x(cycle),x2:x(cycle),y1:20,y2:190,stroke:'#d9e1da','stroke-dasharray':'3 4'});node('text',{x:x(cycle),y:227,fill:'#526772','font-size':12,'text-anchor':i===0?'start':i===4?'end':'middle'},cycle.toLocaleString())}
[['SDA',0],['SCL',1],['IRQ_N',2]].forEach(([label,bit],index)=>{const baseline=55+index*65,high=baseline-20,low=baseline+8;node('text',{x:10,y:baseline,fill:'#152e3a','font-size':13,'font-family':'monospace'},label);const rows=old.pin_changes;let initial=rows[0];for(const row of rows){if(row.cycle<=start)initial=row;else break}let level=(initial.resolved>>bit)&1,d='M '+left+' '+(level?high:low);for(const row of rows){if(row.cycle<=start||row.cycle>end)continue;const next=(row.resolved>>bit)&1;if(next!==level){d+=' H '+x(row.cycle)+' V '+(next?high:low);level=next}}d+=' H '+x(end);node('path',{d,fill:'none',stroke:bit===2?'#a3431d':'#096b61','stroke-width':2})});
node('text',{x:940,y:242,fill:'#526772','font-size':10,'text-anchor':'end'},'Recorded 20 MHz core cycles');
const cursor=node('line',{x1:x(start),x2:x(start),y1:14,y2:193,stroke:'#152e3a','stroke-width':1.5});
function draw(){const found=chapters.findIndex(c=>position<c.end),index=found<0?chapters.length-1:found,chapter=chapters[index];if(index!==currentChapter){currentChapter=index;scenes.forEach((name,i)=>el('scene-'+name).hidden=i!==index);el('role').textContent=chapter.role;el('chapter-title').textContent=chapter.title;el('caption').textContent=chapter.caption;[...el('chapters').children].forEach((button,i)=>button.setAttribute('aria-current',i===index?'true':'false'));el('host-role').classList.toggle('active',[1,4].includes(index));el('chip-role').classList.toggle('active',index===2)}el('clock').textContent=format(position)+' / '+format(payload.duration_seconds);el('progress').value=String(position);
const fraction=Math.max(0,Math.min(1,(position-chapters[2].start)/(chapters[2].end-chapters[2].start))),scaled=fraction*(milestones.length-1),a=Math.min(milestones.length-2,Math.floor(scaled)),blend=Math.min(1,scaled-a),cycle=Math.round(milestones[a][1]+(milestones[a+1][1]-milestones[a][1])*blend);cursor.setAttribute('x1',String(x(cycle)));cursor.setAttribute('x2',String(x(cycle)));const milestone=Math.min(milestones.length-1,Math.floor(scaled));el('wire-stage').textContent=milestones[milestone][0];el('wire-cycle').textContent='Core cycle '+cycle.toLocaleString()+' · +'+(cycle-old.proposal_cycle).toLocaleString()+' from proposal';[...el('wire-events').children].forEach((item,i)=>item.classList.toggle('active',i===milestone));}
function stop(){playing=false;lastTick=null;if(frame!==null)cancelAnimationFrame(frame);frame=null;el('play').textContent='Play walkthrough'}
function tick(now){if(!playing)return;if(lastTick!==null)position=Math.min(payload.duration_seconds,position+(now-lastTick)/1000);lastTick=now;draw();if(position>=payload.duration_seconds){stop();return}frame=requestAnimationFrame(tick)}
el('play').addEventListener('click',()=>{if(playing){stop();return}if(position>=payload.duration_seconds)position=0;playing=true;lastTick=null;el('play').textContent='Pause';frame=requestAnimationFrame(tick)});
el('restart').addEventListener('click',()=>{stop();position=0;draw()});el('progress').addEventListener('input',()=>{stop();position=Number(el('progress').value);draw()});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});draw();
})();
