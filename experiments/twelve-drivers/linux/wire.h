/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef BUSCRAFT_MATRIX_WIRE_H
#define BUSCRAFT_MATRIX_WIRE_H
#include <linux/types.h>

#define FIXTURE_PATH "/dev/buscraft-matrix"
#define FIXTURE_I2C_NAME "Buscraft simulated I2C"
#define FIXTURE_DATA_LEN 6

struct fixture_packet {
    __u32 sequence;
    __s32 status;
    __u8 address, written, length, phase;
    __u8 data[FIXTURE_DATA_LEN];
};
#endif
