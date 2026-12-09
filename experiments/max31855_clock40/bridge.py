# SPDX-License-Identifier: Apache-2.0
"""Reuse the streaming bridge with explicit clock, firmware and RTL selection.

The retained bridge source is copied unchanged. Its module-level dependencies
are configured per instance, so historical modules and defaults are not mutated.
The derived testbench and all compile inputs are retained beside each trace.
"""
import importlib.util
import json
from pathlib import Path

from experiments.application_sensor_paths import bridge as base
from experiments.max31855.program import assembled_program
from tools.uart_program import uart_program
from experiments.max31855_clock40.plan import clock, CORE_SHA


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('testbench derivation context differs: ' + old)
    return text.replace(old, new, 1)


def testbench(source, selected):
    period = selected['core_period_ns']
    text = replace(source, 'always #25 clk=~clk;', f'always #{period / 2:g} clk=~clk;')
    text = replace(text, 'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd;',
                   'integer sensor_words,uart_words,trace_fd,samples_fd,meta_fd,clock_fd;')
    text = replace(text, ' task ticks(input integer count);',
                   ' always @(posedge clk) if(trace_on)\n' +
                   '  $fdisplay(clock_fd,"%0.0f",($realtime-trace_zero)*1000.0);\n\n' +
                   ' task ticks(input integer count);')
    text = replace(text, '  samples_fd=$fopen({output_dir,"/samples.csv"},"w");',
                   '  samples_fd=$fopen({output_dir,"/samples.csv"},"w");\n' +
                   '  clock_fd=$fopen({output_dir,"/clock-edges.csv"},"w");\n' +
                   '  $fdisplay(clock_fd,"time_ps");')
    text = replace(text, '     $fclose(trace_fd);$fclose(samples_fd);',
                   '     $fclose(trace_fd);$fclose(samples_fd);$fclose(clock_fd);')
    text = replace(text, '    9:begin', '''    3:begin
     start_time=$time-trace_zero;ext[7]=0;ext[0]=0;
     #860000;end_time=$time-trace_zero;
     if(oe[5]!==0 || uo[7]!==1)$fatal(1,"stalled sensor did not fault/release");
     $display("STALLED %0d %0d %0d",command_sequence,start_time,end_time);
     $fflush(32'h80000001);
    end
    9:begin''')
    return text


def make_bridge(case_dir, root, iverilog, vvp, profileword, *, clock_profile, words=None):
    selected = clock(clock_profile)  # Validate before creating files or starting a process.
    folder = Path(case_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    copied = folder / 'retained_bridge.py'
    copied.write_bytes(Path(base.__file__).read_bytes())
    spec = importlib.util.spec_from_file_location('configured_max31855_bridge', copied)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.assembled_program = lambda word: assembled_program(word, selected['sensor_watchdog_units'])
    module.uart_program = lambda payload, unused_period, profile: uart_program(
        payload, selected['peer_uart_period_clocks'], profile)
    hashes = dict(base.RTL_HASHES)
    if selected['core'] != 'src/flex_core.v':
        del hashes['src/flex_core.v']
        hashes[selected['core']] = CORE_SHA
    module.RTL_HASHES = hashes
    source = Path(base.__file__).with_name('bridge_tb.v').read_text()
    derived = folder / 'bridge_tb.v'
    derived.write_text(testbench(source, selected))

    class ConfiguredBridge(module.SensorBridge):
        def __init__(self):
            self.expected_words = words
            self.images = {}
            super().__init__(folder, root, iverilog, vvp, profileword)
            self.retain_image(profileword)
            base.write_json(folder / 'clock-config.json', dict(selected=selected,
                rtl_hashes=hashes, base_bridge_sha256=base.sha(base.__file__),
                retained_bridge_sha256=base.sha(copied), testbench_sha256=base.sha(derived)))

        def retain_image(self, word):
            path = folder / 'sensor.hex'
            self.images[f'{word:08x}'] = dict(sha256=base.sha(path),
                words=[int(s, 16) for s in path.read_text().splitlines()])

        def reload(self, word):
            super().reload(word)
            self.retain_image(word)

        def transfer(self, length=4):
            if self.expected_words is not None:
                index = len(self.frames)
                if index >= len(self.expected_words):
                    raise ValueError('unexpected additional SPI transfer')
                self.reload(int(self.expected_words[index], 16))
            return super().transfer(length)

        def stall(self):
            fields = self._request(3, 0)
            if len(fields) != 4 or fields[:2] != ['STALLED', str(self.sequence)]:
                self._abort('invalid stalled-clock response')
            start, end = map(int, fields[2:])
            if start != self.time or end-start != 860000:
                self._abort('stalled-clock interval differs')
            self.time = end
            base.write_json(folder / 'stall.json', dict(start_ns=start, end_ns=end))

        def close(self):
            result = super().close()
            base.write_json(folder / 'images.json', self.images)
            return result

    return ConfiguredBridge()
