#include "host.h"
#include "mcp23017_program.h"
#include <string.h>
static uint64_t now(mh_host*h){return h->hal.now_us(h->hal.context);}
static void delay(mh_host*h,uint32_t us){h->hal.delay_us(h->hal.context,us);}
static uint32_t gpio(mh_host*h){return h->hal.read_gpio(h->hal.context);}
static void put(mh_host*h,uint32_t m,uint32_t v){h->hal.write_gpio(h->hal.context,m,v);}
static uint8_t status(mh_host*h){return (uint8_t)(gpio(h)>>12);}
static uint64_t cycle(mh_host*h){uint32_t n=h->hal.available(h->hal.context);return n?(uint64_t)n*16-1:0;}
static void event(mh_host*h,uint32_t k,uint64_t t,uint32_t v){if(h->hal.event)h->hal.event(h->hal.context,k,t,v);}
static bool abort_host(mh_host*h,mh_error e){
 if(!h->error)h->error=e;
 event(h,MH_TRACE_ABORT,cycle(h),h->error); /* Records refusal BEFORE reset cleanup. */
 h->session.aborted=true;put(h,MH_RESET|MH_TRIGGER|MH_POLICY,0);
 if(h->started_us)h->elapsed_us=now(h)-h->started_us;
 return false;
}
static bool model(mh_host*h,me_error e){if(!e)return true;h->model_error=e;return abort_host(h,MH_SESSION);}
static uint32_t encoded(me_effect e){return e.response|((uint32_t)(e.before&&!e.after)<<8)|((uint32_t)e.reg<<16)|((uint32_t)e.index<<24);}
static bool drain(mh_host*h){
 uint32_t n=h->hal.available(h->hal.context);
 if(n<h->scanned_words||n>=MH_CAPTURE_WORDS||h->hal.capture_loss(h->hal.context))return abort_host(h,MH_CAPTURE_LOSS);
 for(;h->scanned_words<n;++h->scanned_words){
  uint32_t w=h->hal.word(h->hal.context,h->scanned_words);
  if(w==(uint32_t)h->previous_pads*UINT32_C(0x55555555))continue;
  for(unsigned j=0;j<16;++j){
   uint8_t v=(w>>(2*j))&3,old=h->previous_pads;uint64_t t=(uint64_t)h->scanned_words*16+j;
   if((v&2)&&(old&2)&&((v^old)&1)){
    if(h->queue_write-h->queue_read==16)return abort_host(h,MH_CAPTURE_LOSS);
    h->queue[h->queue_write++&15]=(mh_boundary){(v&1)?MH_TRACE_STOP:MH_TRACE_START,t};
   }
   if(h->session.launched){
    if(!(old&2)&&(v&2)&&h->session.bits<8){if(!model(h,me_bit(&h->session,v&1,t)))return false;}
    else if((old&2)&&!(v&2)&&h->session.bits==8){
     me_effect e=h->session.grant.effect;
     if(!model(h,me_commit(&h->session,t)))return false;
     ++h->commits;event(h,MH_TRACE_COMMIT,t,encoded(e));
    }
   }
   h->previous_pads=v;
  }
 }
 h->samples=n*16;return true;
}
static bool healthy(mh_host*h){
 if(h->error)return false;
 if(h->deadline&&now(h)>=h->deadline)return abort_host(h,MH_TIMEOUT);
 uint8_t s=status(h);if(s&64)return abort_host(h,MH_CORE_FAULT);if(s&128)return abort_host(h,MH_LOADER_ERROR);
 return drain(h);
}
static bool command(mh_host*h,uint8_t c,uint8_t d){
 if(!healthy(h))return false;
 if(!!(gpio(h)&MH_ACK)!=h->request)return abort_host(h,MH_ACK_DESYNC);
 put(h,0x6ffu,d|((uint32_t)c<<9));delay(h,1);
 if(!healthy(h))return false;
 h->request=!h->request;put(h,MH_REQUEST,h->request?MH_REQUEST:0);
 uint64_t end=now(h)+100;
 while(!!(gpio(h)&MH_ACK)!=h->request){if(!healthy(h))return false;if(now(h)>=end)return abort_host(h,MH_ACK_TIMEOUT);delay(h,1);}
 delay(h,1);++h->commands;return healthy(h);
}
static bool stage(mh_host*h,uint8_t r,uint8_t v){return command(h,1,v)&&command(h,3,r);}
static bool pause_at(mh_host*h,unsigned done){
 while(healthy(h)){
  if((status(h)&0x30)==0x30)return true;
  if((gpio(h)&MH_DONE)&&done!=2){if(done==1)return false;return abort_host(h,MH_UNEXPECTED_DONE);}
  delay(h,1);
 }return false;
}
static bool arm(mh_host*h,uint8_t pc){
 if((status(h)&0x30)!=0x30)return abort_host(h,MH_SHAPE);
 return stage(h,7,pc)&&command(h,3,5);
}
static bool routine(mh_host*h,uint8_t pc){return arm(h,pc)&&pause_at(h,0);}
static bool boundary(mh_host*h,uint32_t kind){
 while(healthy(h)){
  if(h->queue_read!=h->queue_write){mh_boundary b=h->queue[h->queue_read++&15];if(b.kind!=kind)return abort_host(h,MH_BOUNDARY_ORDER);event(h,kind,b.cycle,0);return true;}
  delay(h,1);
 }return false;
}
static bool rx(mh_host*h,uint8_t *v){if(!command(h,3,3))return false;*v=status(h)&15;if(!command(h,3,4))return false;*v|=(status(h)&15)<<4;event(h,MH_TRACE_BYTE,cycle(h),*v);return true;}
static bool receive(mh_host*h,uint8_t*v){return routine(h,MP_PC_RECEIVE)&&rx(h,v);}
static uint8_t reverse(uint8_t v){v=((v&0x55)<<1)|((v>>1)&0x55);v=((v&0x33)<<2)|((v>>2)&0x33);return (v<<4)|(v>>4);}
static bool transmit(mh_host*h,unsigned index){
 me_proposal p;me_grant g;
 if(!healthy(h)||!model(h,me_prepare(&h->session,cycle(h),&p)))return false;
 event(h,MH_TRACE_PROPOSAL,cycle(h),encoded(p.effects[0])|((uint32_t)p.divergent<<9));
 uint8_t choice=0;
 if(p.divergent||(h->stale_control&&p.effects[0].before&&(h->session.reg==16||h->session.reg==18))){
  ++h->decisions;if(h->decisions!=1)return abort_host(h,MH_SHAPE);
  if(h->stall_us)delay(h,h->stall_us);
  uint64_t end=now(h)+h->decision_us;
  while(now(h)<end){if(!healthy(h))return false;delay(h,1);}
  if(h->stale_control){
   if(!model(h,me_input(&h->session,0,cycle(h))))return false;
   event(h,MH_TRACE_INPUT,cycle(h),0);delay(h,1);if(!healthy(h))return false;
   if(!model(h,me_input(&h->session,1,cycle(h))))return false;
   event(h,MH_TRACE_INPUT,cycle(h),1);
  }
  choice=p.divergent?h->policy:0;
 }
 if(!healthy(h)||!model(h,me_authorize(&h->session,p.id,choice,cycle(h),&g)))return false;
 event(h,MH_TRACE_GRANT,cycle(h),encoded(g.effect));
 put(h,MH_POLICY,(g.effect.before&&!g.effect.after)?MH_POLICY:0);
 if(!stage(h,6,reverse(g.effect.response))||!stage(h,7,MP_PC_TRANSMIT)||!healthy(h))return false;
 if(!model(h,me_launch(&h->session,g.id,cycle(h),MH_GUARD_CYCLES)))return false;
 event(h,MH_TRACE_LAUNCH,cycle(h),encoded(g.effect));
 if(!command(h,3,5)||!pause_at(h,0)||!healthy(h))return false;
 if(h->session.launched||!h->session.committed)return abort_host(h,MH_SHAPE);
 uint8_t ack;if(!rx(h,&ack))return false;
 event(h,MH_TRACE_MASTER_ACK,cycle(h),ack&1);
 if((ack&1)!=index)return abort_host(h,MH_SHAPE);
 return true;
}
void mh_init(mh_host*h,mh_hal hal,uint8_t policy,uint8_t mask,uint32_t decision,bool stale,bool input,uint32_t stall){
 memset(h,0,sizeof(*h));h->hal=hal;h->policy=policy;h->model_mask=mask;h->decision_us=decision;h->stale_control=stale;h->input_event=input;h->stall_us=stall;h->previous_pads=3;
}
bool mh_run(mh_host*h){
 if((h->policy!=ME_CLEAR&&h->policy!=ME_PRESERVE)||!(h->model_mask&h->policy))return abort_host(h,MH_ARGUMENT);
 if(!model(h,me_init(&h->session,h->model_mask)))return false;
 put(h,MH_RESET|MH_TRIGGER|MH_REQUEST|MH_POLICY|0x6ffu,0);delay(h,10);put(h,MH_RESET,MH_RESET);delay(h,5);
 if(gpio(h)&(MH_ACK|MH_DONE))return abort_host(h,MH_ACK_DESYNC);
 if(!command(h,3,2)||!command(h,0,0))return false;
 for(unsigned i=0;i<MP_WORD_COUNT;++i)if(!command(h,1,(uint8_t)mcp23017_program[i])||!command(h,2,(uint8_t)(mcp23017_program[i]>>8)))return false;
 if(((gpio(h)>>26)&3)!=3)return abort_host(h,MH_SHAPE);
 h->started_us=now(h);h->deadline=h->started_us+MH_STAGE_US;
 if(!command(h,3,1)||!pause_at(h,0))return false;
 if(h->input_event){if(!routine(h,MP_PC_IRQ_ASSERT)||!model(h,me_input(&h->session,1,0)))return false;event(h,MH_TRACE_INPUT,0,1);}
 if(!arm(h,MP_PC_START))return false;
 put(h,MH_TRIGGER,MH_TRIGGER);h->triggered=true;
 for(;;){
  if(!pause_at(h,1)){
   if(h->error)return false;
   if(!h->transfers||h->queue_read!=h->queue_write||h->previous_pads!=3)return abort_host(h,MH_UNEXPECTED_DONE);
   break;
  }
  uint8_t addr,reg;
  if(h->transfers>=8||!boundary(h,MH_TRACE_START)||!rx(h,&addr))return h->error?false:abort_host(h,MH_SHAPE);
  if(addr!=0x40)return abort_host(h,MH_SHAPE);
  if(!routine(h,MP_PC_ACK)||!receive(h,&reg))return false;
  if(reg>20||(reg&1))return abort_host(h,MH_SHAPE);
  if(!routine(h,MP_PC_ACK)||!routine(h,MP_PC_BOUNDARY)||!boundary(h,MH_TRACE_START)||!receive(h,&addr))return false;
  if(addr!=0x41)return abort_host(h,MH_SHAPE);
  if(!routine(h,MP_PC_ACK)||!model(h,me_begin(&h->session,reg,cycle(h)))||!transmit(h,0)||!transmit(h,1))return false;
  if(!arm(h,MP_PC_FINAL_STOP)||!pause_at(h,2)||!boundary(h,MH_TRACE_STOP)||!model(h,me_finish(&h->session,cycle(h))))return false;
  ++h->transfers;if(!arm(h,MP_PC_START))return false;
 }
 event(h,MH_TRACE_DONE,cycle(h),h->session.pending);delay(h,2); /* Recorder sees DONE before reset releases IRQ. */
 h->elapsed_us=now(h)-h->started_us;put(h,MH_RESET|MH_TRIGGER|MH_POLICY,0);return true;
}
const char *mh_error_str(mh_error e){static const char*n[]={"ok","argument","timeout","ack_timeout","ack_desync","core_fault","loader_error","capture_loss","boundary_order","session","shape","unexpected_done"};return e<=MH_UNEXPECTED_DONE?n[e]:"unknown";}
