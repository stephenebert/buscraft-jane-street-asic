/* Bounded BANK0, sequential 16-bit read, only GPA0 pin-change IRQ enabled.
 * No writes, electrical GPIO input or full MCP device emulation. Later input
 * changes keep the first capture but invalidate held response proposals. */
#include "effect_session.h"
#include <string.h>
static me_error at(me_session *s,uint64_t t) {
 if(s->aborted)return ME_ABORTED;
 if(t<s->time)return ME_ORDER;
 s->time=t;return ME_OK;
}
static uint8_t response(me_session *s,uint8_t a) {
 if(a<=1)return 255;
 if(a==4)return 1;
 if(a==14)return s->pending;
 if(a==16)return s->capture;
 if(a==18)return s->gpio;
 return 0;
}
static me_effect effect(me_session *s,uint8_t choice) {
 uint8_t a=s->reg+s->index;
 bool clear=choice==ME_CLEAR && s->pending && (a==16 || a==18);
 return (me_effect){response(s,a),s->pending,s->pending&&!clear,clear?s->pending_event:0,s->reg,s->index};
}
static bool equal(me_effect a,me_effect b) {
 return a.response==b.response&&a.before==b.before&&a.after==b.after&&a.consumed==b.consumed&&a.reg==b.reg&&a.index==b.index;
}
me_error me_init(me_session *s,uint8_t mask) {
 memset(s,0,sizeof(*s));if(!mask||mask>3)return ME_ARGUMENT;s->mask=mask;return ME_OK;
}
me_error me_input(me_session *s,uint8_t level,uint64_t t) {
 me_error e=at(s,t);if(e)return e;if(level>1)return ME_ARGUMENT;
 if(s->launched)return ME_ORDER;
 if(level!=s->gpio){s->gpio=level;++s->generation;if(!s->pending){s->capture=level;s->pending=true;s->pending_event=s->generation;}}
 return ME_OK;
}
me_error me_begin(me_session *s,uint8_t reg,uint64_t t) {
 me_error e=at(s,t);if(e)return e;if(s->reading||reg>20||(reg&1))return ME_ORDER;
 s->reg=reg;s->index=0;s->reading=true;s->proposal.id=s->grant.id=0;return ME_OK;
}
me_error me_prepare(me_session *s,uint64_t t,me_proposal *p) {
 me_error e=at(s,t);if(e)return e;if(!s->reading||s->index>1||s->launched)return ME_ORDER;
 uint8_t active=s->selected?s->selected:s->mask;
 s->proposal=(me_proposal){.id=++s->serial,.generation=s->generation,.cycle=t,.expires=t+ME_HOLD_CYCLES};
 s->proposal.effects[0]=effect(s,ME_CLEAR);s->proposal.effects[1]=effect(s,ME_PRESERVE);
 s->proposal.divergent=active==ME_PAIRED&&!equal(s->proposal.effects[0],s->proposal.effects[1]);
 s->grant.id=0;s->committed=false;*p=s->proposal;return ME_OK;
}
me_error me_authorize(me_session *s,uint32_t id,uint8_t choice,uint64_t t,me_grant *g) {
 me_error e=at(s,t);if(e)return e;
 if(!id||id!=s->proposal.id||s->grant.id||s->launched)return ME_ORDER;
 if(s->proposal.generation!=s->generation)return ME_STALE;
 if(t>s->proposal.expires)return ME_EXPIRED;
 uint8_t active=s->selected?s->selected:s->mask;
 if(s->proposal.divergent){if(choice!=ME_CLEAR&&choice!=ME_PRESERVE)return ME_ARGUMENT;}
 else {if(choice)return ME_ARGUMENT;choice=active==ME_PRESERVE?ME_PRESERVE:ME_CLEAR;}
 if(!(active&choice))return ME_ARGUMENT;
 s->grant=(me_grant){++s->serial,id,s->generation,s->proposal.expires,choice,s->proposal.effects[choice-1]};
 *g=s->grant;return ME_OK;
}
me_error me_launch(me_session *s,uint32_t id,uint64_t t,uint32_t guard) {
 me_error e=at(s,t);if(e)return e;
 if(!id||id!=s->grant.id||s->launched||s->committed)return ME_ORDER;
 if(s->generation!=s->grant.generation)return ME_STALE;
 if(t>s->grant.expires||guard>s->grant.expires-t)return ME_EXPIRED;
 s->launched=true;s->launch_cycle=t;s->bits=s->observed=0;return ME_OK;
}
me_error me_bit(me_session *s,uint8_t bit,uint64_t t) {
 me_error e=at(s,t);if(e)return e;
 if(!s->launched||s->bits>=8||bit>1||t<=s->launch_cycle)return ME_ORDER;
 if(t>s->grant.expires)return ME_EXPIRED;
 s->observed=(uint8_t)((s->observed<<1)|bit);++s->bits;s->last_bit_cycle=t;return ME_OK;
}
me_error me_commit(me_session *s,uint64_t t) {
 me_error e=at(s,t);if(e)return e;
 if(!s->launched||s->bits!=8||t<=s->last_bit_cycle)return ME_EARLY;
 if(t>s->grant.expires)return ME_EXPIRED;
 if(s->generation!=s->grant.generation||!equal(effect(s,s->grant.choice),s->grant.effect))return ME_STALE;
 if(s->observed!=s->grant.effect.response)return ME_DATA;
 if(s->proposal.divergent)s->selected=s->grant.choice;
 if(s->grant.effect.consumed)s->pending=false;
 s->launched=false;s->committed=true;++s->index;return ME_OK;
}
me_error me_finish(me_session *s,uint64_t t) {
 me_error e=at(s,t);if(e)return e;
 if(!s->reading||s->index!=2||s->launched)return ME_ORDER;
 s->reading=false;s->proposal.id=s->grant.id=0;return ME_OK;
}
const char *me_error_str(me_error e){static const char *n[]={"ok","argument","order","stale","expired","early","data","aborted"};return e<=ME_ABORTED?n[e]:"unknown";}
