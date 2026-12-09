/* SPDX-License-Identifier: GPL-2.0-only */
/* Test-only wrapper around the real buffered application's read call.
 * This is application syscall-result injection, not a sensor transport fault.
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
ssize_t __real_read(int fd, void *data, size_t count);
ssize_t __wrap_read(int fd, void *data, size_t count)
{
    static int injected;
    const char *mode = getenv("BC_INJECT_READ");
    if (!injected && mode && strcmp(mode, "none") && count == 4) {
        injected = 1;
        fprintf(stderr, "MX_INJECT read=%s count=%zu\n", mode, count);
        if (!strcmp(mode, "EAGAIN")) { errno = EAGAIN; return -1; }
        if (!strcmp(mode, "EINTR")) { errno = EINTR; return -1; }
        if (!strcmp(mode, "EIO")) { errno = EIO; return -1; }
        if (!strcmp(mode, "ZERO")) return 0;
        if (!strcmp(mode, "PARTIAL")) {
            ssize_t result = __real_read(fd, data, count);
            return result == 4 ? 3 : result;
        }
        errno = EINVAL;
        return -1;
    }
    return __real_read(fd, data, count);
}
