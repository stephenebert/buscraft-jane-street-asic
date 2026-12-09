#include "effect_session.h"
#include <assert.h>
static void bits(me_session*s,uint8_t v,uint64_t t){for(unsigned i=0;i<8;++i)assert(me_bit(s,(v>>(7-i))&1,t+i*2)==ME_OK);}
int session_check(unsigned mode){
 me_session s;me_proposal p;me_grant g;
 assert(me_init(&s,mode==6?ME_CLEAR:ME_PAIRED)==ME_OK);
 assert(me_input(&s,1,1)==ME_OK);assert(me_begin(&s,16,2)==ME_OK);assert(me_prepare(&s,3,&p)==ME_OK);
 assert(p.effects[0].response==1&&p.effects[1].response==1&&p.effects[0].consumed==1&&!p.effects[1].consumed);
 if(mode==1){assert(me_input(&s,0,4)==ME_OK);assert(me_input(&s,1,5)==ME_OK);assert(me_authorize(&s,p.id,ME_CLEAR,6,&g)==ME_STALE);return 1;}
 if(mode==2){assert(me_authorize(&s,p.id,ME_CLEAR,p.expires+1,&g)==ME_EXPIRED);return 1;}
 if(mode==3){assert(me_authorize(&s,p.id+1,ME_CLEAR,4,&g)==ME_ORDER);return 1;}
 unsigned choice=mode==4?ME_PRESERVE:ME_CLEAR;
 assert(me_authorize(&s,p.id,mode==6?0:choice,4,&g)==ME_OK);assert(s.pending);
 if(mode==7){assert(me_launch(&s,g.id,p.expires-1,2)==ME_EXPIRED);return 1;}
 assert(me_launch(&s,g.id,5,20)==ME_OK);assert(s.pending);assert(me_commit(&s,6)==ME_EARLY);
 bits(&s,mode==5?0:1,7);
 if(mode==5){assert(me_commit(&s,23)==ME_DATA);return 1;}
 assert(me_commit(&s,21)==ME_EARLY);assert(me_commit(&s,23)==ME_OK);
 assert(s.pending==(choice==ME_PRESERVE));assert(s.index==1);assert(me_commit(&s,24)==ME_EARLY);
 assert(me_prepare(&s,25,&p)==ME_OK);assert(!p.divergent&&p.effects[0].response==0);
 assert(me_authorize(&s,p.id,0,26,&g)==ME_OK);assert(me_launch(&s,g.id,27,20)==ME_OK);bits(&s,0,28);
 assert(me_commit(&s,44)==ME_OK);assert(me_finish(&s,45)==ME_OK);return 1;
}
