# SPDX-License-Identifier: Apache-2.0
"""Public-pin RTL fixture with separate modeled time and simulator wall time."""
import json
import os
import socket
import subprocess
import time
from pathlib import Path

import cocotb
from cocotb.triggers import Edge, First, Timer
from cocotb.utils import get_sim_time


@cocotb.test()
async def profile_controller(dut):
    out = Path(os.environ['BOARD_OUTPUT'])
    api_ns = int(os.environ['API_COST_NS'])
    phase_ns = int(os.environ['INITIAL_PHASE_NS'])
    server = socket.socket(socket.AF_INET)
    server.bind(('127.0.0.1', 0))
    server.listen(1)
    server.settimeout(30)
    log = (out/'client.log').open('w')
    command = json.loads(os.environ['CLIENT_COMMAND']) + [
        str(server.getsockname()[1]), os.environ['PAYLOAD']]
    child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    dut.manual_clk.value = 0
    dut.pwm_enabled.value = 0
    dut.rst_n.value = 0
    dut.ena.value = 0
    dut.ui_in.value = 0
    dut.uio_in.value = 3
    await Timer(1+phase_ns, unit='ns')
    state = dict(pico_oe=0, host=0, bus=3)
    pins, calls, marks, acks, outputs, bus_rows = [], [], [], [], [], []
    tasks = []
    handles = []
    began_wall = time.perf_counter_ns()

    def sample():
        return dict(t_ps=int(get_sim_time(unit='ps')), clk=int(dut.clk.value),
            rst_n=int(dut.rst_n.value), ena=int(dut.ena.value),
            ui_in=int(dut.ui_in.value), uio_in=int(dut.uio_in.value),
            uo_out=int(dut.uo_out.value), uio_out=int(dut.uio_out.value),
            uio_oe=int(dut.uio_oe.value), pwm=int(dut.pwm_enabled.value),
            edges=int(dut.rising_edges.value), pico_oe=state['pico_oe'])

    def drive():
        dut.uio_in.value = state['bus'] | (state['host'] & state['pico_oe'])

    async def observe_acks():
        previous = int(dut.uo_out.value) & 1
        while True:
            await Edge(dut.uo_out)
            await Timer(1, unit='ps')
            current = int(dut.uo_out.value) & 1
            if current != previous:
                acks.append(sample())
                previous = current

    async def observe_outputs():
        outputs.append(sample())
        while True:
            await First(dut.uio_out.value_change, dut.uio_oe.value_change)
            await Timer(1, unit='ps')
            outputs.append(sample())

    tasks.extend([cocotb.start_soon(observe_acks()),
                  cocotb.start_soon(observe_outputs())])

    async def bus(delay):
        await Timer(delay, unit='us')

        async def put(value, label=''):
            state['bus'] = value
            drive()
            bus_rows.append(dict(t_ps=int(get_sim_time(unit='ps')),
                                 drive=value, label=label))
            await Timer(6, unit='us')

        async def start():
            await put(1)
            await put(3)
            await put(2, 'start')
            await put(0)

        async def byte(value, label):
            for bit in range(7, -1, -1):
                data = value >> bit & 1
                await put(data)
                await put(data | 2)
            await put(0)
            await put(2, 'ack '+label)
            await put(0)

        await start()
        await byte(0x40, 'write address')
        await byte(0x0e, 'pointer')
        await start()
        await byte(0x41, 'read address')
        await byte(0, 'data zero')
        for bit in range(8):
            await put(2)
            await put(0, 'data one fall %d' % (bit+1))
        await put(1)
        await put(3, 'controller nack')
        await put(0)
        await put(2)
        await put(3, 'stop')

    try:
        connection, _ = server.accept()
        connection.settimeout(30)
        stream = connection.makefile('rwb', buffering=0)
        handles = [stream, connection]
        while True:
            line = stream.readline()
            if not line:
                raise RuntimeError('controller exited without finishing')
            request = json.loads(line)
            op, value = request['op'], None
            before = int(get_sim_time(unit='ps'))
            if op == 'write':
                name, value_in = request['name'], request['value']
                if name == 'ui_in':
                    dut.ui_in.value = value_in
                elif name == 'uio_oe_pico':
                    assert value_in == 0
                    state['pico_oe'] = value_in
                    drive()
                elif name == 'uio_in':
                    state['host'] = value_in
                    drive()
                else:
                    raise AssertionError(name)
            elif op == 'read':
                value = state['pico_oe'] if request['name'] == 'uio_oe_pico' else sample()[request['name']]
            elif op == 'direction':
                if request['port'] == 'uio':
                    assert request['value'] == 0
                    state['pico_oe'] &= ~(1 << request['index'])
            elif op == 'pull':
                assert request['port'] == 'uio' and request['value'] is None
            elif op == 'clock_owned':
                pass
            elif op == 'clock':
                assert not int(dut.pwm_enabled.value)
                dut.manual_clk.value = request['value']
            elif op == 'reset':
                dut.rst_n.value = request['value']
            elif op == 'select':
                assert not int(dut.rst_n.value)
                dut.ena.value = 1
                state.update(pico_oe=0, bus=3)
                drive()
            elif op == 'wait':
                await Timer(request['ms'], unit='ms')
            elif op == 'wait_us':
                await Timer(request['us'], unit='us')
            elif op == 'ticks_us':
                value = int(get_sim_time(unit='us')) % (1 << 30)
            elif op == 'pwm':
                assert int(dut.rst_n.value) == 0
                assert (request['frequency'], request['duty'], request['max_rp']) == (20_000_000, 32768, 133_000_000)
                dut.pwm_enabled.value = 1
            elif op == 'stop_pwm':
                dut.pwm_enabled.value = 0
                dut.manual_clk.value = 0
            elif op == 'frequency':
                value = 20_000_000
            elif op == 'launch_bus':
                tasks.append(cocotb.start_soon(bus(request['delay_us'])))
            elif op == 'checkpoint':
                value = sample()
            elif op == 'mark':
                value = sample()
                marks.append(dict(case=request['case'], stage=request['stage'],
                                  pins=value, rpc_index=len(calls),
                                  wall_ns=time.perf_counter_ns()-began_wall))
            elif op == 'finish':
                (out/'result.json').write_text(json.dumps(dict(status='passed',
                    report=request['report']), indent=2)+'\n')
            else:
                raise AssertionError(op)
            # Markers and final report are instrumentation, not board operations.
            if op not in ('mark', 'finish'):
                await Timer(api_ns, unit='ns')
            current = sample()
            assert not current['pico_oe'] & current['uio_oe']
            pins.append(current)
            response = dict(id=request['id'], value=value)
            calls.append(dict(request=request, response=response,
                              start_ps=before, end_ps=current['t_ps']))
            stream.write((json.dumps(response)+'\n').encode())
            if op == 'finish':
                break
        child.wait(timeout=10)
        assert child.returncode == 0
    finally:
        if child.poll() is None:
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
        for task in tasks:
            if not task.done():
                task.cancel()
        for handle in handles:
            handle.close()
        log.close()
        server.close()
        for name, values in (('pins', pins), ('rpc', calls), ('marks', marks),
                             ('acks', acks), ('outputs', outputs), ('bus', bus_rows)):
            (out/(name+'.json')).write_text(json.dumps(values, indent=2)+'\n')
