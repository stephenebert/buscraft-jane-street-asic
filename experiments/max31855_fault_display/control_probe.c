/* SPDX-License-Identifier: GPL-2.0-only */
#include <math.h>
#include <stdlib.h>
#include "fault_display.h"

int main(int argc, char **argv)
{
    struct iio_channel_info c[2] = {
        {.name="in_temp", .generic_name="in_temp", .index=0, .bytes=2,
         .bits_used=14, .shift=2, .mask=16383, .be=1, .is_signed=1, .scale=250},
        {.name="in_temp_ambient", .generic_name="in_temp", .index=1, .bytes=2,
         .bits_used=12, .shift=4, .mask=4095, .be=1, .is_signed=1, .scale=62.5},
    };
    if (argc == 3 && !strcmp(argv[1], "decode")) {
        unsigned char bytes[4];
        char output[256];
        if (strlen(argv[2]) != 8) return 2;
        for (unsigned i=0; i<4; ++i) {
            char part[3] = {argv[2][2*i], argv[2][2*i+1], 0}, *end;
            unsigned long value = strtoul(part, &end, 16);
            if (*end || end == part || value > 255) return 2;
            bytes[i] = value;
        }
        int ret = max31855_format(bytes, 4, output, sizeof(output));
        if (ret) return 3;
        puts(output);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "layout")) {
        const char *device = "maxim_thermocouple";
        int count = 2;
        const char *test = argv[2];
        if (!strcmp(test,"valid")) {}
        else if (!strcmp(test,"other_device")) device="unrelated_sensor";
        else if (!strcmp(test,"max6675_layout")) {c[0].bits_used=13; c[0].shift=3; count=1;}
        else if (!strcmp(test,"timestamp_enabled")) count=3;
        else if (!strcmp(test,"missing_channel")) count=1;
        else if (!strcmp(test,"reversed_index")) {c[0].index=1;c[1].index=0;}
        else if (!strcmp(test,"wrong_name")) c[1].name="in_voltage";
        else if (!strcmp(test,"wrong_generic")) c[1].generic_name="in_voltage";
        else if (!strcmp(test,"wrong_endian")) c[0].be=0;
        else if (!strcmp(test,"unsigned")) c[1].is_signed=0;
        else if (!strcmp(test,"wrong_storage")) c[0].bytes=4;
        else if (!strcmp(test,"wrong_bits")) c[1].bits_used=13;
        else if (!strcmp(test,"wrong_shift")) c[1].shift=3;
        else if (!strcmp(test,"wrong_mask")) c[1].mask=8191;
        else if (!strcmp(test,"generic_ambient_scale")) c[1].scale=250;
        else if (!strcmp(test,"nan_scale")) c[1].scale=NAN;
        else if (!strcmp(test,"offset")) c[0].offset=1;
        else return 2;
        printf("layout_return=%d\n", max31855_layout(device,c,count));
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "length")) {
        uint8_t data[8]={0}; char output[256];
        printf("format_return=%d\n",max31855_format(data,(size_t)atoi(argv[2]),output,sizeof(output)));
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "read")) {
        long count; int error, used = 0;
        if (sscanf(argv[2], "%ld:%d%n", &count, &error, &used) != 2 || argv[2][used])
            return 2;
        printf("read_result=%d\n", max31855_read_result((ssize_t)count, error));
        return 0;
    }
    return 2;
}
