/* Keep the Linux read(2) boundary explicit and observe actual GPIO requests.
 * Separate process exchanges live start pulses for sensor transitions.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <fcntl.h>
#include <stdint.h>
#include <time.h>
#include <errno.h>
#include <signal.h>
#include <sys/wait.h>
#include "link.h"
static const char *temp="/sys/bus/iio/devices/iio:device0/in_temp_input";
static int serial;
static void require(int cond,const char *where)
{
    if(!cond){perror(where);exit(3);}
}
static long long ns(void)
{
    struct timespec t;
    require(clock_gettime(CLOCK_MONOTONIC,&t)==0,"clock");
    return t.tv_sec*1000000000LL+t.tv_nsec;
}
static void pause_us(long us)
{
    struct timespec t={.tv_sec=us/1000000,.tv_nsec=1000*(us%1000000)};
    while(nanosleep(&t,&t)) require(errno==EINTR,"nanosleep");
}
static void send_line(char *s)
{
    size_t n=strlen(s);
    require(write(serial,s,n)==(ssize_t)n,"vport write");
}
static void relay(int fd)
{
    struct reading packet;
    int ctl=open("/dev/sensor_link",O_RDWR);
    FILE *in=fdopen(dup(serial),"r");
    char s[256];
    unsigned id;
    require(ctl>=0 && in!=NULL,"relay");
    require(write(fd,"R",1)==1,"ready");
    close(fd);
    for(;;) {
        require(read(ctl,&packet,sizeof(packet))==sizeof(packet),"link request");
        snprintf(s,sizeof(s),"START %u %lld %lld %lld\n",packet.seq,packet.start,packet.low,packet.prev_end);
        send_line(s);
        require(fscanf(in," EDGES %u",&id)==1 && id==packet.seq,"edge id");
        for(int i=0;i<COUNT;i++) require(fscanf(in," %u",&packet.edge[i])==1,"edge value");
        require(write(ctl,&packet,sizeof(packet))==sizeof(packet),"link answer");
    }
}
static void trial(int which)
{
    char s[256],buf[48],state[4096];
    int fd=open(temp,O_RDONLY);
    require(fd>=0,"temperature");
    long long begin=ns();
    ssize_t n=read(fd,buf,sizeof(buf)-1);
    int code=n<0?errno:0;
    long long end=ns();
    close(fd);
    require(n<0 || (n>0 && buf[n-1]=='\n'),"temperature result");
    if(n>0)buf[n-1]=0;else strcpy(buf,"NA");
    /* The driver uses the falling edge ending bit 40. Leave the final
     * 50 us terminal low and the last release in the observed interval. */
    pause_us(350);
    fd=open("/sys/devices/platform/dht11/capture",O_RDONLY);
    require(fd>=0,"trace file");
    n=read(fd,state,sizeof(state)-1);
    require(n>0 && n<sizeof(state)-1,"trace");
    close(fd);
    state[n]=0;
    int starts,releases,driven,edges,calls,res;
    long long start,low,base,last,at;
    require(sscanf(state,"STATE %d %d %d %d %d %lld %lld %lld %lld %lld %d",
             &starts,&releases,&driven,&edges,&calls,&start,&low,&base,&last,&at,&res)==11,"state");
    snprintf(s,sizeof(s),"READ %d %lld %lld %d %s %d %d %d %d %d %lld %lld %lld %lld %lld %d\n",
         which,begin,end,code,buf,starts,releases,driven,edges,calls,start,low,base,last,at,res);
    send_line(s);
    printf("RETURN %s%s",s,state);
    fflush(stdout);
}
int main(int argc,char **argv)
{
    int fd[2];
    char ready;
    require(argc==2,"mode");
    require(pipe(fd)==0,"pipe");
    serial=open("/dev/vport0p1",O_RDWR);
    require(serial>=0,"vport");
    int child=fork();
    require(child>=0,"fork");
    if(!child){close(fd[0]);relay(fd[1]);return 1;}
    close(fd[1]);
    require(read(fd[0],&ready,1)==1,"child ready");
    close(fd[0]);
    trial(1);
    pause_us(!strcmp(argv[1],"primed") ? 2100000 : 1800);
    trial(2);
    if(!strcmp(argv[1],"expiry")) {pause_us(2100000);trial(3);}
    if(!strcmp(argv[1],"primed")) {pause_us(1800);trial(3);}
    kill(child,SIGTERM);
    waitpid(child,NULL,0);
    send_line("DONE\n");
    require(read(serial,&ready,1)==1 && ready=='K',"shutdown");
    return 0;
}
