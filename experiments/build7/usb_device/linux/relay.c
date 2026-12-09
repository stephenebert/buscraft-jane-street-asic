// SPDX-License-Identifier: Apache-2.0
// Connect the guest's USB/IP virtual host controller to the serial bridge.
// Only control requests with no OUT payload are supported in this experiment.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <unistd.h>

static void require(int ok, const char *s)
{
    if (!ok) {
        fprintf(stderr, "FAIL %s errno=%d\n", s, errno);
        exit(1);
    }
}

// Binary usbmon's 48-byte API header. The monitor sees SET_ADDRESS even
// though the virtual host controller completes it locally before USB/IP.
struct get_record {
    uint8_t *header;
    uint8_t *data;
    size_t count;
};

static void drain_monitor(int fd)
{
    uint8_t header[48], data[128];
    struct get_record arg = { header, data, sizeof(data) };
    while (ioctl(fd, _IOW(0x92, 6, struct get_record), &arg) == 0) {
        if (header[11] == 1 || header[9] != 2)
            continue; // root hub or non-control transfer
        int32_t status;
        uint32_t count;
        memcpy(&status, header + 28, 4);
        memcpy(&count, header + 36, 4);
        require(count <= sizeof(data), "oversize control");
        char line[310];
        int pos = snprintf(line, sizeof(line), "MON %c %d ", header[8], status);
        if (header[8] == 'S') {
            require(header[14] == 0, "missing usbmon setup");
            for (int i = 40; i < 48; i++)
                pos += snprintf(line + pos, sizeof(line) - pos, "%02x", header[i]);
        } else if (!count) {
            line[pos++] = '-';
            line[pos] = 0;
        } else {
            for (unsigned i = 0; i < count; i++)
                pos += snprintf(line + pos, sizeof(line) - pos, "%02x", data[i]);
        }
        puts(line);
    }
    require(errno == EAGAIN, "reading usbmon");
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    int mon = open("/dev/usbmon1", O_RDONLY | O_NONBLOCK);
    require(mon >= 0, "open usbmon1");
    int fds[2];
    require(!socketpair(AF_UNIX, SOCK_STREAM, 0, fds), "socketpair");
    int attach = open("/sys/devices/platform/vhci_hcd.0/attach", O_WRONLY);
    require(attach >= 0, "attach node");
    char text[300];
    int n = snprintf(text, sizeof(text), "0 %d 65537 1\n", fds[0]);
    require(write(attach, text, n) == n, "attach low-speed port");
    close(attach);
    int configured = 0;
    for (int i = 0; i < 32; i++) {
        struct pollfd fd = { .fd = fds[1], .events = POLLIN };
        int rc = poll(&fd, 1, configured ? 500 : 5000);
        if (configured && !rc)
            break;
        require(rc == 1, "USB/IP submit timeout");
        uint32_t req[12], reply[12] = {0};
        require(recv(fds[1], req, sizeof(req), MSG_WAITALL) == sizeof(req), "short submit");
        unsigned char *setup = (unsigned char *)&req[10];
        unsigned len = ntohl(req[6]);
        require(ntohl(req[0]) == 1 && ntohl(req[2]) == 65537 && req[4] == 0, "expected EP0");
        require(len == (unsigned)(setup[6] + 256 * setup[7]) && len <= 128 &&
                (ntohl(req[3]) == (setup[0] >> 7)) && (!len || (setup[0] & 128)), "control form");
        drain_monitor(mon);
        n = snprintf(text, sizeof(text), "URB %u ", ntohl(req[1]));
        for (int j = 0; j < 8; j++)
            n += snprintf(text + n, sizeof(text) - n, "%02x", setup[j]);
        puts(text);
        require(fgets(text, sizeof(text), stdin) != NULL, "reading USB reply");
        text[strcspn(text, "\r\n")] = 0;
        unsigned char data[128];
        unsigned size = 0;
        if (!strcmp(text, "STALL")) {
            reply[5] = htonl((uint32_t)-EPIPE);
        } else {
            require(!strncmp(text, "OK ", 3), "reply header");
            size = strlen(text + 3) / 2;
            require(size <= len && strlen(text + 3) == 2 * size, "reply length");
            for (unsigned j = 0; j < size; j++)
                require(sscanf(text + 3 + j * 2, "%2hhx", &data[j]) == 1, "hex byte");
            configured |= (setup[0] == 0 && setup[1] == 9 && setup[2] == 1);
        }
        reply[0] = htonl(3);
        reply[1] = req[1];
        reply[6] = htonl(size);
        require(write(fds[1], reply, sizeof(reply)) == sizeof(reply), "return submit");
        require(write(fds[1], data, size) == (ssize_t)size, "return bytes");
    }
    drain_monitor(mon);
    require(configured, "SET_CONFIGURATION missing");
    // Keep the endpoint alive during lsusb and sysfs inspection.
    require(system("/inspect") == 0, "guest USB inspection");
    puts("PASS guest inspection");
    return 0;
}
