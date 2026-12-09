#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build an opt-in sensor-aware derivative; leave both generic examples untouched."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
MAIN = "a9e4ea2cd4c6f89d367fe390c291481d7cd36cd873ccd0e68b6a378fdc45c5fc"
HELPER = "71645bb8412372c535b2556109c3788d073345cb39e309f5eb6c5246d8a0dd7d"
HEADER = "98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    with Path(path).open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def lifecycle(source):
    """Give only the specialized utility ownership-aware cleanup."""
    source = source.replace("static bool current_trigger_set = false;", """static bool current_trigger_set = false;
static bool buffer_touched = false;
static volatile sig_atomic_t stop_signal = 0;""", 1)
    start = source.index("static void cleanup(void)")
    end = source.index("static void register_cleanup(void)", start)
    source = source[:start] + r'''static int cleanup(void)
{
    int first = 0, ret;

    /* A trigger cannot be detached while its buffer is enabled. Flags are
     * set before writes, since a failed verification may follow mutation. */
    if (buffer_touched) {
        ret = write_sysfs_int("enable", buf_dir_name, 0);
        if (ret < 0) {
            fprintf(stderr, "Failed to disable buffer: %s\n", strerror(-ret));
            first = ret;
        } else {
            buffer_touched = false;
        }
    }
    if (current_trigger_set) {
        ret = write_sysfs_string("trigger/current_trigger", dev_dir_name, "NULL");
        if (ret < 0) {
            fprintf(stderr, "Failed to disable trigger: %s\n", strerror(-ret));
            if (!first)
                first = ret;
        } else {
            current_trigger_set = false;
        }
    }
    return first;
}

static void sig_handler(int signum)
{
    /* Sysfs writes and stdio are not async-signal-safe. Main owns cleanup. */
    stop_signal = signum;
}

''' + source[end:]
    trigger = '\tif (!notrigger) {\n\t\tprintf("%s %s\\n", dev_dir_name, trigger_name);'
    source = source.replace(trigger, r'''    /* Do not take over another capture. Exclusive device access is still
     * required: sysfs configuration is not an atomic ownership protocol. */
    ret = read_sysfs_posint("enable", buf_dir_name);
    if (ret != 0) {
        fprintf(stderr, "MAX31855_BUFFER_NOT_IDLE\n");
        if (ret > 0)
            ret = -EBUSY;
        goto error;
    }
    if (!notrigger) {
        char previous_trigger[IIO_MAX_NAME_LENGTH] = {0};
        ret = read_sysfs_string("trigger/current_trigger", dev_dir_name, previous_trigger);
        if ((ret < 0 && ret != -ENODATA) || (ret >= 0 && previous_trigger[0])) {
            fprintf(stderr, "MAX31855_TRIGGER_NOT_IDLE\n");
            if (ret >= 0)
                ret = -EBUSY;
            goto error;
        }
    }
    if (stop_signal) {
        ret = -stop_signal;
        goto error;
    }
''' + trigger, 1)
    source = source.replace('\t\tret = write_sysfs_string_and_verify("trigger/current_trigger",',
                            '\t\tcurrent_trigger_set = true;\n\t\tret = write_sysfs_string_and_verify("trigger/current_trigger",', 1)
    source = source.replace('\tret = write_sysfs_int("enable", buf_dir_name, 1);',
                            '\tbuffer_touched = true;\n\tret = write_sysfs_int("enable", buf_dir_name, 1);', 1)
    loop = '\tfor (j = 0; j < num_loops || num_loops < 0; j++) {'
    source = source.replace(loop, loop + r'''
        if (stop_signal) {
            ret = -stop_signal;
            goto error;
        }''', 1)
    # A signal between the stop check and poll must not leave an infinite wait.
    # Poll timeouts, like interrupted reads, do not consume capture iterations.
    source = source.replace('poll(&pfd, 1, -1)', 'poll(&pfd, 1, 100)', 1)
    source = source.replace('} else if (ret == 0) {\n\t\t\t\tcontinue;',
                            '} else if (ret == 0) {\n\t\t\t\t--j;\n\t\t\t\tcontinue;', 1)
    source = source.replace('error:\n\tcleanup();', r'''error:
    {
        int cleanup_ret = cleanup();
        if (ret >= 0 && cleanup_ret < 0)
            ret = cleanup_ret;
        if (stop_signal) {
            fprintf(stderr, "Caught signal %d\n", (int)stop_signal);
            ret = -stop_signal;
        }
    }''', 1)
    return source


def specialize(source):
    if hashlib.sha256(source.encode()).hexdigest() != MAIN:
        raise ValueError("pinned generic main differs")
    start = source.index("static void print1byte(")
    end = source.index("static int enable_disable_all_channels", start)
    source = source[:start] + '''#include <limits.h>
#include "fault_display.h"

/* Parse before narrowing or looking up a device. Only decimal digits are
 * accepted; the capture-count option handles its documented -1 separately. */
static int max31855_number(const char *text, unsigned long long maximum,
                          unsigned long long *value)
{
    unsigned long long result = 0;
    const unsigned char *p = (const unsigned char *)text;
    if (!p || !*p)
        return -EINVAL;
    for (; *p; ++p) {
        unsigned int digit;
        if (*p < '0' || *p > '9')
            return -EINVAL;
        digit = *p - '0';
        if (result > maximum / 10 ||
            (result == maximum / 10 && digit > maximum % 10))
            return -ERANGE;
        result = result * 10 + digit;
    }
    *value = result;
    return 0;
}

static void process_scan(char *data, struct iio_channel_info *channels,
                         int num_channels)
{
    char output[256];
    (void)channels;
    (void)num_channels;
    if (max31855_format((const uint8_t *)data, 4, output, sizeof(output))) {
        fprintf(stderr, "MAX31855_FORMAT_ERROR\\n");
        exit(2);
    }
    puts(output);
}

''' + source[end:]
    source = source.replace("\tchar *dummy;\n", "\tunsigned long long parsed;\n", 1)
    numeric = {
        "b": ("INT_MAX", "buffer_idx", "int"),
        "c": ("LLONG_MAX", "num_loops", "long long"),
        "l": ("ULONG_MAX", "buf_len", "unsigned long"),
        "N": ("INT_MAX", "dev_num", "int"),
        "T": ("INT_MAX", "trig_num", "int"),
        "w": ("ULONG_MAX", "timedelay", "unsigned long"),
    }
    for option, (maximum, variable, c_type) in numeric.items():
        start = source.index("\t\tcase '" + option + "':\n")
        end = source.index("\t\t\tbreak;", start) + len("\t\t\tbreak;")
        special = ("\t\t\tif (!strcmp(optarg, \"-1\")) {\n"
                   "\t\t\t\tnum_loops = -1;\n\t\t\t\tbreak;\n\t\t\t}\n") if option == "c" else ""
        replacement = ("\t\tcase '" + option + "':\n" + special +
                       f"\t\t\tret = max31855_number(optarg, {maximum}, &parsed);\n" +
                       "\t\t\tif (ret) {\n" +
                       "\t\t\t\tfprintf(stderr, \"MAX31855_NUMBER_REJECTED option=-%c\\n\", c);\n" +
                       "\t\t\t\tgoto error;\n\t\t\t}\n" +
                       f"\t\t\t{variable} = ({c_type})parsed;\n\t\t\tbreak;")
        source = source[:start] + replacement + source[end:]
    anchor = "\t/* Find the device requested */"
    source = source.replace(anchor, '''    /* Specialized mode does not auto-modify channels or accept other layouts. */
    if (autochannels != AUTOCHANNELS_DISABLED || buffer_idx != 0 || noevents ||
        !buf_len || buf_len > 1048576) {
        fprintf(stderr, "MAX31855_OPTIONS_REJECTED\\n");
        ret = -EINVAL;
        goto error;
    }

''' + anchor, 1)
    anchor = "\tif (num_channels && autochannels == AUTOCHANNELS_ENABLED &&"
    source = source.replace(anchor, '''    /* Validate before trigger selection, buffer writes, or device reads. */
    if (max31855_layout(device_name, channels, num_channels)) {
        fprintf(stderr, "MAX31855_LAYOUT_REJECTED\\n");
        ret = -EINVAL;
        goto error;
    }
''' + anchor, 1)
    usage_start = source.index("static void print_usage(void)")
    usage_end = source.index("static enum autochan autochannels", usage_start)
    source = source[:usage_start] + """static void print_usage(void)
{
    fprintf(stderr, "Usage: iio_max31855_fault_buffer -N <device> -t <trigger> [-l length] [-c count]\\n"
            "  -n <name> and -T <number> select by device name or trigger number.\\n"
            "  -g selects trigger-less mode; -c -1 captures until interrupted.\\n"
            "Requires validated MAX31855 two-channel buffer0 with timestamp disabled.\\n"
            "Automatic channels, nonzero buffer index and event-less mode are unsupported.\\n");
}

""" + source[usage_end:]
    read_start = source.index("\t\tif (read_size < 0) {", source.index("read_size = read(buf_fd"))
    read_end = source.index("\t\tfor (i = 0; i < read_size / scan_size; i++)", read_start)
    source = source[:read_start] + """        {
            int outcome = max31855_read_result(read_size, errno);
            if (!outcome) {
                /* A retry is not one of the requested capture iterations. */
                --j;
                continue;
            }
            if (outcome < 0) {
                fprintf(stderr, "MAX31855_PARTIAL_SCAN_OR_READ_ERROR bytes=%zd error=%d raw=", read_size, -outcome);
                for (i = 0; i < read_size; ++i)
                    fprintf(stderr, "%02x", (unsigned char)data[i]);
                fputc('\\n', stderr);
                ret = outcome;
                goto error;
            }
        }
""" + source[read_end:]
    if "MAX31855_PARTIAL_SCAN" not in source:
        raise ValueError("read-path patch context differs")
    return lifecycle(source)


def build(scale_utility, output):
    scale_utility, output = Path(scale_utility), Path(output)
    for name, digest in (("iio_generic_buffer.c", MAIN), ("iio_utils.c", HELPER), ("iio_utils.h", HEADER)):
        if sha(scale_utility / "patched" / name) != digest:
            raise ValueError("source binding differs: " + name)
    output.mkdir(parents=True, exist_ok=False)
    source = output / "source"
    source.mkdir()
    main = (scale_utility / "patched/iio_generic_buffer.c").read_text()
    specialized = specialize(main)
    (source / "iio_max31855_fault_buffer.c").write_text(specialized)
    (output / "specialized-main.patch").write_text("".join(difflib.unified_diff(main.splitlines(True), specialized.splitlines(True),
        fromfile="a/iio_generic_buffer.c", tofile="b/iio_max31855_fault_buffer.c")))
    for name in ("iio_utils.c", "iio_utils.h"):
        shutil.copy2(scale_utility / "patched" / name, source / name)
    for name in ("fault_display.h", "control_probe.c"):
        shutil.copy2(ROOT / "experiments/max31855_fault_display" / name, source / name)
    shutil.copytree(scale_utility / "include", output / "include")
    commands = []
    for binary, main_name in (("iio_max31855_fault_buffer", "iio_max31855_fault_buffer.c"), ("control_probe", "control_probe.c")):
        command = ["gcc", "-static", "-O2", "-Wall", "-Wextra", "-D_GNU_SOURCE", "-I" + str(output / "include"),
                   str(source / main_name), str(source / "iio_utils.c"), "-o", str(output / binary)]
        result = subprocess.run(command, capture_output=True, text=True)
        (output / (binary + "-build.log")).write_text(result.stdout + result.stderr)
        result.check_returncode()
        commands.append(command)
    receipt = dict(schema="max31855-fault-display-build-v1", original_main_sha256=MAIN,
                   repaired_helper_sha256=HELPER, scale_utility_build_sha256=sha(scale_utility / "build.json"),
                   specialized_main_sha256=sha(source / "iio_max31855_fault_buffer.c"),
                   source_hashes={str(p.relative_to(output)): sha(p) for p in output.rglob("*") if p.is_file() and p.suffix in (".c", ".h")},
                   binaries={n: sha(output / n) for n in ("iio_max31855_fault_buffer", "control_probe")}, commands=commands,
                   compiler=subprocess.check_output(["gcc", "--version"], text=True),
                   alias="Isolated legacy guest executes /iio_generic_buffer; it contains the explicitly named specialized binary")
    save(output / "build.json", receipt)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale-utility", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.scale_utility.resolve(), args.output.resolve()), indent=2))
