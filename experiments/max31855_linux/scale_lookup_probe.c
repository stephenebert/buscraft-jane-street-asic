// SPDX-License-Identifier: GPL-2.0-only
// Link the unmodified upstream helper and observe its actual directory lookup.
#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include "iio_utils.h"

static int listing(const char *path)
{
    DIR *dir = opendir(path);
    const struct dirent *entry;
    int first = 1;
    if (!dir)
        return -1;
    putchar('[');
    while ((entry = readdir(dir))) {
        if (!first)
            putchar(',');
        // The runner creates only fixed alphanumeric/underscore names here.
        printf("\"%s\"", entry->d_name);
        first = 0;
    }
    putchar(']');
    return closedir(dir);
}

int main(int argc, char **argv)
{
    float scale = -999.0f;
    int ret;
    if (argc != 2)
        return 2;
    printf("{\"before\":");
    if (listing(argv[1]))
        return 3;
    ret = iioutils_get_param_float(&scale, "scale", argv[1],
                                   "in_temp_ambient", "in_temp");
    printf(",\"return_code\":%d,\"scale\":%.9g,\"raw320_millidegrees\":%.9g,\"after\":",
           ret, scale, 320.0 * scale);
    if (listing(argv[1]))
        return 4;
    puts("}");
    return 0;
}
