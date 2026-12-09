"""Derive a guest while retaining all ordinary initialization and diagnostics."""
from experiments.reply_sequence.linux.run import replace
from experiments.max31855_clock40.run import guest_cleanup


def source(original):
    text=guest_cleanup(original)
    text=replace(text,'static int fixture = -1;', 'static int fixture = -1;\nstatic int extra_reads = 0;')
    text=replace(text,'static void generic_scans(int device)',r'''static void arm_sequence(void)
{
    struct mx_state state = fixture_state();
    char request[80], response[80];
    unsigned int completed;
    int fd, used = 0, consumed = 0;
    char trailing;
    if (state.busy || state.started != state.completed ||
        state.completed != (unsigned int)(5 + extra_reads)) {
        errno = EPROTO; die("arm boundary accounting");
    }
    fd = open_retry("/dev/vport0p2", O_RDWR);
    snprintf(request, sizeof(request), "ARM %u 0\n", state.completed);
    printf("MX_ARM_REQUEST completed=%u\n", state.completed);
    write_all(fd, request, strlen(request));
    while (used < (int)sizeof(response)-1) {
        ssize_t n = read(fd, response+used, 1);
        if (n < 0 && errno == EINTR) continue;
        if (n != 1) { errno = EPIPE; die("arm EOF"); }
        if (response[used++] == '\n') break;
    }
    if (!used || response[used-1] != '\n') { errno = EPROTO; die("arm unterminated response"); }
    response[used] = 0;
    if (sscanf(response, "ARMED %u 0%n", &completed, &consumed) != 1 ||
        completed != state.completed ||
        sscanf(response+consumed, " %c", &trailing) == 1) {
        errno = EPROTO; die("arm response");
    }
    close(fd);
    printf("MX_ARM_ACK completed=%u\n", completed);
}

static void generic_scans(int device)''')
    text=replace(text,'    printf("MX_GENERIC_ENABLE_BARRIER\\n");','    printf("MX_GENERIC_ENABLE_BARRIER\\n");\n    arm_sequence();')
    text=replace(text,'    int device, status;','''    int device, status;
    const char *extra = getenv("BUSCRAFT_EXTRA_READS");
    if (extra) {
        char *end;
        long value = strtol(extra, &end, 10);
        if (*end || value < 0 || value > 7) { errno = EINVAL; die("extra diagnostic count"); }
        extra_reads = (int)value;
    }''')
    text=replace(text,'    printf("MX_PHASE generic\\n");','''    printf("MX_EXTRA_COUNT %d\\n", extra_reads);
    for (int i=0; i<extra_reads; ++i) {
        printf("MX_EXTRA_READ index=%d\\n", i);
        direct_read("temp");
    }
    printf("MX_PHASE generic\\n");''')
    text=replace(text,'state.started != 8 || state.completed != 8','state.started != (unsigned int)(8+extra_reads) || state.completed != (unsigned int)(8+extra_reads)')
    # These exact calls must survive derivation; no original SPI read is removed.
    for phrase in ('MX_IOC_PROBE','    direct_read("temp");','    direct_read("temp_ambient");','    raw_scans(device);','    metadata();'):
        if phrase not in text:raise ValueError('required original path missing: '+phrase)
    return text
