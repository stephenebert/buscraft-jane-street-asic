# SPDX-License-Identifier: Apache-2.0
"""Gate switching in matched windows of production firmware, without the upload."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import argparse
import json
import os
import subprocess

from ..blind import run as base
from ..spi_uart import run as serial

TOP = base.NET.removesuffix('.nl.v')
WINDOW_PS = 12_800_000
CASES = ['stopped', 'burst-base', 'uart-base', 'can-race']
HERE = Path(__file__).resolve().parent


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    base.check_inputs()
    kit = Path(os.environ['B7_PHYSICAL'])
    base.extract_models(kit, root, True)
    with ZipFile(kit) as z:
        with ZipFile(BytesIO(z.read('build7-qualification.zip'))) as build:
            for name in build.namelist():
                if name.startswith(
                    ('lib/', 'final/spef/nom/', 'final/sdc/')
                ) and not name.endswith('/'):
                    (root / Path(name).name).write_bytes(build.read(name))
    source = (serial.HERE / 'pins_tb.sv').read_text()
    idle = '        if (size1) begin\n            upload(1,size1);'
    active = '        origin=$time; capture=1; sample();'
    base.require(source.count(idle) == source.count(active) == 1, 'fixture instrumentation')
    source = source.replace(
        idle,
        """        if ($test$plusargs("STOPPED")) begin
            upload(1,size1);
            ticks(100);
            $dumpfile("raw.vcd"); $dumpvars(0,dut);
            #12800000;
            if (oe !== 0) $fatal(1,"not released");
            $display("stopped and released");
            $finish;
        end
"""
        + idle,
    ).replace(active, active + '\n        $dumpfile("raw.vcd"); $dumpvars(0,dut);')
    (root / 'window.sv').write_text(source)
    subprocess.run(
        [
            'iverilog',
            '-g2012',
            '-DFUNCTIONAL',
            '-s',
            'pins_tb',
            '-I',
            base.LOADER.parent,
            '-I',
            base.ROOT / 'src',
            '-o',
            'pins.vvp',
            *base.RAM,
            *base.CELLS,
            base.NET,
            'window.sv',
        ],
        cwd=root,
        check=True,
    )


def window(path, output):
    first = None
    with path.open('rb') as source, output.open('wb') as dest:
        for line in source:
            if line.startswith(b'#'):
                t = int(line[1:])
                if first is None:
                    first = t
                if t - first >= WINDOW_PS:
                    break
                line = f'#{t - first}\n'.encode()
            dest.write(line)
        base.require(first is not None and t - first >= WINDOW_PS, 'short VCD')
        dest.write(f'#{WINDOW_PS}\n'.encode())
    return first


def can_capture(root):
    """Observe a data-field interval after the first arbitration loss."""
    from ..can_transceiver import run as can

    out = root / 'can-race'
    out.mkdir()
    can.setup(out, False)
    source = (can.HERE / 'can_tb.sv').read_text()
    probe = """
    initial begin
        @(negedge request_n);
        #160000000;
        $dumpfile("raw.vcd"); $dumpvars(0,dut);
        #12800000;
        $fflush(trace);
        $display("end of sample");
        $finish;
    end
"""
    (out / 'race.sv').write_text(source.replace('endmodule', probe + 'endmodule'))
    sources = [root / name for name in (*base.RAM, *base.CELLS, base.NET)]
    subprocess.run(
        [
            'iverilog',
            '-g2012',
            '-DFUNCTIONAL',
            '-s',
            'can_tb',
            '-I',
            base.LOADER.parent,
            '-I',
            base.ROOT / 'src',
            '-o',
            'race.vvp',
            *sources,
            'race.sv',
        ],
        cwd=out,
        check=True,
    )
    with (out / 'run.log').open('w') as log:
        subprocess.run(
            ['vvp', 'race.vvp'], cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True
        )
    pins = (out / 'events.csv').read_bytes()
    full = (base.ROOT / 'results/build7/can_transceiver/rtl.csv').read_bytes()
    base.require(
        'end of sample' in (out / 'run.log').read_text()
        and len(pins.splitlines()) > 60
        and full.startswith(pins),
        'CAN prefix',
    )
    start = window(out / 'raw.vcd', out / 'activity.vcd')
    (out / 'window.json').write_text(
        json.dumps(
            dict(
                start_ps=start,
                elapsed_ps=WINDOW_PS,
                pin_sha256=sha256(pins).hexdigest(),
                prefix_bytes=len(pins),
            )
        )
    )
    (out / 'raw.vcd').unlink()
    print('can-race', start, flush=True)


def capture(root, name):
    if name == 'can-race':
        return can_capture(root)
    trial = 'uart-base' if name == 'stopped' else name
    out = root / name
    out.mkdir()
    peer = serial.CASES[trial]
    sizes = [0, 0]
    for i, text in enumerate(serial.programs(trial.split('-')[0])):
        (out / f'{i}.hex').write_text(text)
        sizes[i] = len(text.splitlines())
    cmd = [
        'vvp',
        '../pins.vvp',
        f'+SIZE0={sizes[0]}',
        f'+SIZE1={sizes[1]}',
        '+COUNT=4',
        f'+PEER={peer}',
        '+BAD=0',
    ]
    if name == 'stopped':
        cmd.append('+STOPPED')
    with (out / 'run.log').open('w') as log:
        subprocess.run(cmd, cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    text = (out / 'run.log').read_text()
    reference = base.ROOT / 'results/build7/spi_uart' / name / 'pins.csv'
    if name == 'stopped':
        base.require('stopped and released' in text, 'idle')
    else:
        base.require(
            'released' in text and reference.read_bytes() == (out / 'pins.csv').read_bytes(),
            'gate behavior changed',
        )
    start = window(out / 'raw.vcd', out / 'activity.vcd')
    print(name, start, flush=True)
    (out / 'window.json').write_text(
        json.dumps(
            dict(
                start_ps=start,
                elapsed_ps=WINDOW_PS,
                pin_sha256=sha256((out / 'pins.csv').read_bytes()).hexdigest()
                if name != 'stopped'
                else None,
            )
        )
    )
    (out / 'raw.vcd').unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    folder = parser.parse_args().out.resolve()
    prepare(folder)
    for name in CASES:
        capture(folder, name)
