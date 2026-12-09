# SPDX-License-Identifier: GPL-2.0-only
"""Generate explicit V1/V2 subscription variants of the unchanged broker loop."""
from pathlib import Path
from experiments.both_edge_repair.patches import once

ROOT=Path(__file__).resolve().parents[2]


def guest(spec):
    text=(ROOT/'experiments/short_pulse_linux/guest.c').read_text()
    edge=spec['edge_request'];abi=spec['abi'];low=spec['active_low']
    if abi=='v1':
        macro={'rising':'GPIOEVENT_REQUEST_RISING_EDGE','falling':'GPIOEVENT_REQUEST_FALLING_EDGE','both':'GPIOEVENT_REQUEST_BOTH_EDGES'}[edge]
        text=once(text,'event.eventflags = GPIOEVENT_REQUEST_RISING_EDGE;',f'event.eventflags = {macro};')
        if low:text=once(text,'event.handleflags = GPIOHANDLE_REQUEST_INPUT;','event.handleflags = GPIOHANDLE_REQUEST_INPUT | GPIOHANDLE_REQUEST_ACTIVE_LOW;')
        live='''    {
        struct gpiohandle_data live = {0};
        if (ioctl(event.fd, GPIOHANDLE_GET_LINE_VALUES_IOCTL, &live)) die("live event-line GPIO read");
        printf("BE_LIVE value=%u\\n", live.values[0]);
    }
'''
    else:
        if abi!='v2':raise ValueError('unsupported ABI')
        text=once(text,'struct gpioevent_request event = { 0 };','struct gpio_v2_line_request event = { 0 };')
        start=text.index('    event.lineoffset = 0;');end=text.index('    handle.lineoffsets[0] = 1;',start)
        flags='GPIO_V2_LINE_FLAG_INPUT'
        if edge in ('rising','both'):flags+=' | GPIO_V2_LINE_FLAG_EDGE_RISING'
        if edge in ('falling','both'):flags+=' | GPIO_V2_LINE_FLAG_EDGE_FALLING'
        if low:flags+=' | GPIO_V2_LINE_FLAG_ACTIVE_LOW'
        block=f'''    event.offsets[0] = 0;
    event.num_lines = 1;
    event.config.flags = {flags};
    strcpy(event.consumer, "li-event-observer-v2");
    if (ioctl(gpio, GPIO_V2_GET_LINE_IOCTL, &event)) die("GPA0 V2 event request");
'''
        text=text[:start]+block+text[end:]
        text=once(text,'struct gpioevent_data data;','struct gpio_v2_line_event data;')
        text=once(text,'(unsigned long long)data.timestamp','(unsigned long long)data.timestamp_ns')
        live='''    {
        struct gpio_v2_line_values live = {.mask = 1};
        if (ioctl(event.fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &live)) die("live V2 event-line GPIO read");
        printf("BE_LIVE value=%u\\n", (unsigned int)(live.bits & 1));
    }
'''
    marker=f'    printf("BE_REQUEST abi={abi} edge={edge} active_low={int(low)}\\n");\n'
    text=once(text,'    unmask_before = unmask_count();\n',marker+'    unmask_before = unmask_count();\n')
    text=once(text,'    summary.condition = condition;\n',live+'    if (ioctl(fixture, LI_IOC_STATE, &state)) die("state after live read");\n    summary.condition = condition;\n')
    return text


def physical_outputs():
    text=(ROOT/'experiments/linux_physical_profile/outputs.c').read_text()
    return once(text,'request == GPIO_GET_LINEEVENT_IOCTL && reserved_fd < 0',
        '(request == GPIO_GET_LINEEVENT_IOCTL || request == GPIO_V2_GET_LINE_IOCTL) && reserved_fd < 0')
