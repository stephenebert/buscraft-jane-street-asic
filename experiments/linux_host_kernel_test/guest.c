// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include "../linux_host_bridge/bridge_protocol.h"
static void check(int okay, const char *name)
{ if (!okay) { perror(name);exit(2); } printf("TTB_CHECK %s\n",name); }
static uint64_t now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) {
        perror("clock");
        exit(2);
    }
    return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
int main(void)
{
    int fd=open("/dev/tt-linux-bridge",O_RDWR),rc;
    struct ttb_status s={0};struct ttb_trigger t={0};uint64_t end;
    setvbuf(stdout,NULL,_IOLBF,0);
    check(fd>=0,"module probed");
    rc=open("/dev/tt-linux-bridge",O_RDWR);
    check(rc<0&&errno==EBUSY,"second controller rejected");
    check(!ioctl(fd,TTB_PREPARE,&s)&&s.version==TTB_VERSION&&s.prepared&&!s.parent_active,"prepare quiet parent");
    t.generation=s.generation;t.deadline_ns=now()-1;
    rc=ioctl(fd,TTB_TRIGGER,&t);check(rc<0&&errno==ETIME,"expired kernel lease rejected");
    t.deadline_ns=now()+1000000000ULL;
    rc=ioctl(fd,TTB_TRIGGER,&t);check(rc<0&&errno==ETIME,"unbounded future lease rejected");
    t.generation=s.generation+1;t.deadline_ns=now()+10000000;
    rc=ioctl(fd,TTB_TRIGGER,&t);check(rc<0&&errno==EPROTO,"stale generation rejected");
    check(!ioctl(fd,TTB_STATUS,&s)&&!s.triggered_ns&&!s.other_pending&&!s.parent_irqs,"rejections caused no GPIO assertion");
    t.generation=s.generation;t.deadline_ns=now()+1000000;
    usleep(3000);
    rc=ioctl(fd,TTB_TRIGGER,&t);check(rc<0&&errno==ETIME,"userspace delay rejected inside kernel");
    t.deadline_ns=now()+19000000;
    check(!ioctl(fd,TTB_TRIGGER,&t),"valid trigger accepted");
    end=now()+1000000000;
    do { check(!ioctl(fd,TTB_STATUS,&s),"status"); if (s.other_services) break; usleep(1000); } while(now()<end);
    check(s.other_services==1&&s.parent_irqs==1&&!s.other_pending&&!s.parent_active&&s.triggered_ns&&s.serviced_ns>=s.triggered_ns,"real level IRQ released source");
    check(s.triggered_ns<t.deadline_ns,"trigger preceded deadline");
    rc=ioctl(fd,TTB_TRIGGER,&t);check(rc<0&&errno==EPROTO,"duplicate trigger rejected");
    check(!ioctl(fd,TTB_CANCEL),"cancel");
    check(!ioctl(fd,TTB_STATUS,&s)&&!s.prepared&&!s.other_pending&&!s.parent_active,"cancel idle");
    check(!ioctl(fd,TTB_PREPARE,&s)&&s.prepared&&!s.triggered_ns&&!s.other_services,"new generation reset");
    close(fd);
    fd=open("/dev/tt-linux-bridge",O_RDWR);
    check(fd>=0,"controller reopened");
    check(!ioctl(fd,TTB_STATUS,&s)&&!s.prepared&&!s.other_pending&&!s.parent_active,"close released ownership and source");
    close(fd);puts("TTB_KERNEL_TEST_PASS");return 0;
}
