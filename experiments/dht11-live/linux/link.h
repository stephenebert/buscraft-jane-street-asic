#ifndef LINK_DEFINED
#define LINK_DEFINED
#include <linux/types.h>
#define COUNT 84
struct reading {
    __u32 seq;
    __u32 edge[COUNT];
    __s64 start;
    __s64 low;
    __s64 prev_end;
};
#endif
