#include "host.h"
#include "controller_linux.h"
static mh_host host;
static mcp_controller_result controller;
int fixture_run(mh_hal hal,unsigned policy,unsigned mask,unsigned delay,unsigned stale,unsigned input,unsigned stall){
 mh_init(&host,hal,policy,mask,delay,stale,input,stall);return mh_run(&host);
}
uint64_t fixture_field(unsigned n){switch(n){
 case 0:return host.error;case 1:return host.model_error;case 2:return host.commands;
 case 3:return host.transfers;case 4:return host.decisions;case 5:return host.commits;
 case 6:return host.session.pending;case 7:return host.session.generation;case 8:return host.elapsed_us;
 case 9:return host.session.selected;case 10:return host.samples;default:return UINT64_MAX;
}}
int controller_run(mcp_controller_hal hal,unsigned fixed,unsigned dump,unsigned input){return mcp_controller_run(&hal,fixed,dump,input,&controller);}
int64_t controller_field(unsigned n){switch(n){case 0:return controller.error;case 1:return controller.delivered;
 case 2:return controller.read_count;case 3:return controller.initial_irq;case 4:return controller.after_dump_irq;
 case 5:return controller.final_irq;case 6:return controller.complete;default:return -999;}}
