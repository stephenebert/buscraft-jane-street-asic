# SPDX-License-Identifier: Apache-2.0
"""Public-loader pre-arming before a complete Linux driver's first I2C write.

Both implementations use the same unchanged digital MCP peer, controller,
guest RPC and 50 ns controller quantum. Only the project clock differs:
20 MHz flex-v3 versus 50 MHz Tempo. CPU/IPC waiting advances no simulated time.
Program bytes are frozen by the runner, never inferred from a driver result.
"""
import hashlib
import json
import os
from pathlib import Path
import socket

import cocotb
from cocotb.triggers import Timer

from experiments.linux_integration.bench import now
from experiments.short_pulse_linux.bench import PulseSimulation


def image_sha(words, bits):
    return hashlib.sha256(b''.join(word.to_bytes(bits//8, 'big') for word in words)).hexdigest()


class PreinitSimulation(PulseSimulation):
    def __init__(self, dut, output):
        super().__init__(dut, output, half_period_clocks=100, phase_ns=0)
        self.implementation = os.environ['PREINIT_IMPLEMENTATION']
        if self.implementation not in ('flex-v3', 'tempo'):
            raise ValueError('unsupported pre-init implementation')
        self.program = json.loads(Path(os.environ['PREINIT_PROGRAM']).read_text())
        if self.program['implementation'] != self.implementation:
            raise ValueError('program and implementation differ')
        self.uart_words = list(self.program['engines'][0]['words'])
        self.program_words = list(self.program['engines'][1]['words'])
        self.word_bits = self.program['bits_per_word']
        self.core_period_ps = 50_000 if self.implementation == 'flex-v3' else 20_000
        self._half_clock_index = 0
        self._mark_arm = False
        self._pending_arm = False
        self.prearmed_before_rpc = False
        self.ready_rpc_ps = None
        self.socket_ready_ps = None
        self.hardware_profile = self.implementation

    def status(self):
        if self.implementation == 'tempo':
            fault = (int(self.dut.uo_out.value) >> 7) & 1
            return dict(fault=fault, error=fault, running=None, paused=None, done=None)
        return super().status()

    async def cycle(self, count=1):
        """Advance count * 50 ns; retain fixed controller cadence across chips."""
        half = self.core_period_ps//2
        for _ in range(count):
            if self.controller is not None:
                self.controller.step(self.sda, self.scl)
            for _offset in range(0, 50_000, half):
                self.settle()
                self.dut.clk.value = self._half_clock_index & 1
                self._half_clock_index += 1
                await Timer(1, unit='ps')
                self.settle()
                await Timer(1, unit='ps')
                self.record()
                await Timer(half-2, unit='ps')
            if self.armed and self.status()['fault']:
                raise AssertionError('public fault after pre-arming')

    def mark_armed(self):
        if self.armed:
            raise AssertionError('multiple public arm epochs')
        # Timestamp the request only after its actual public UI value has
        # settled, using the same two-picosecond observer cadence as all pins.
        self._pending_arm = True
        self._mark_arm = False

    def record(self, force=False):
        if self._pending_arm:
            if int(self.dut.ui_in.value) != self.host_data:
                raise AssertionError('public arm request has not settled')
            self.armed_ps = self.uart_origin = now()
            self.armed = True
            self._pending_arm = False
        super().record(force=force)

    async def host_frame(self, transport, nibble, engine=None):
        if self.armed:
            raise AssertionError('host write after pre-arming')
        fields = (nibble << 4) | ((self.engine if engine is None else engine) << 3) | (transport << 1)
        self.host_data = fields | self.request
        self.dut.ui_in.value = self.host_data
        await self.cycle(2)
        self.request ^= 1
        self.host_data = fields | self.request
        self.dut.ui_in.value = self.host_data
        if self._mark_arm:
            self.mark_armed()
        for _ in range(30):
            await self.cycle()
            if int(self.dut.uo_out.value) & 1 == self.request:
                if self.status()['error']:
                    raise AssertionError('flex loader rejected command')
                return
        raise AssertionError('flex public loader timeout')

    async def tempo_frame(self, command, nibble, arm=False):
        if self.armed:
            raise AssertionError('Tempo host write after pre-arming')
        self.request ^= 1
        self.host_data = (self.request << 7) | (command << 4) | nibble
        self.dut.ui_in.value = self.host_data
        if arm:
            self.mark_armed()
        for _ in range(30):
            await self.cycle()
            if (int(self.dut.uo_out.value) >> 4) & 1 == self.request:
                if self.status()['error']:
                    raise AssertionError('Tempo loader rejected command')
                return
        raise AssertionError('Tempo public loader timeout')

    async def tempo_write(self, address, value, arm=False):
        for command, nibble in ((0, address & 15), (1, address >> 4),
                               (2, value & 15), (3, value >> 4)):
            await self.tempo_frame(command, nibble, arm=arm and command == 3)

    async def initialize(self):
        await Timer(1, unit='ps')
        # Tempo resets synchronously. Supply one real positive clock edge
        # with reset asserted before reading any potentially unresolved output.
        # Use the same preparation for both implementations, at their native
        # clock period. cycle() then starts with the next falling edge and its
        # existing half-clock index; no controller or peer activity has begun.
        half = self.core_period_ps//2
        self.dut.clk.value = 0
        await Timer(half, unit='ps')
        self.dut.clk.value = 1
        await Timer(half, unit='ps')
        await self.cycle(6)
        self.dut.rst_n.value = 1
        await self.cycle(5)
        if self.implementation == 'flex-v3':
            await self.configure_routes()
            for engine in (0, 1):
                await self.host(3, 2, engine=engine)
                await self.host(0, 0, engine=engine)
                for word in self.program['engines'][engine]['words']:
                    await self.host(1, word & 255, engine=engine)
                    await self.host(2, word >> 8, engine=engine)
            # Trigger starts while the bus remains idle. UART's last public
            # START request is the common no-further-host-writes epoch.
            await self.host(3, 1, engine=1)
            await self.host_frame(0, 1, engine=0)
            await self.host_frame(1, 0, engine=0)
            self._mark_arm = True
            await self.host_frame(2, 3, engine=0)
        else:
            for engine in self.program['engines']:
                base = engine['engine']*128
                await self.tempo_write(base, 0)
                for address, value in engine['register_writes']:
                    await self.tempo_write(base+address, value)
                await self.tempo_write(base+2, 0)
                for word in engine['words']:
                    for address, shift in ((3, 0), (4, 8), (5, 16)):
                        await self.tempo_write(base+address, (word >> shift) & 255)
            await self.tempo_write(self.program['arm']['address'], self.program['arm']['value'], arm=True)
        self.arm_completed_ps = self.uart_start_completed = now()
        self.prearmed_before_rpc = True
        await self.cycle(100)
        if self.gpa0 or self.target.irq_low or self.target.events:
            raise AssertionError('peripheral activity before Linux connects')
        self.record(force=True)

    async def arm(self, condition):
        """The old guest ARM RPC now checks readiness; it issues no host command."""
        if condition != 'late' or not self.prearmed_before_rpc or not self.armed or self.condition is not None:
            raise AssertionError('exactly one readiness RPC required after pre-arming')
        if self.sda != 1 or self.scl != 1 or self.target.irq_low or self.gpa0:
            raise AssertionError('readiness requires idle bus and inactive event/IRQ')
        if self.target._word(4) != 1 or not self.target._word(0) & 1 or self.target._word(8) & 1:
            raise AssertionError('actual kernel did not configure input-change interrupt')
        self.condition = condition
        self.ready_rpc_ps = now()
        # Retain the old common 5 us advance without reloading or restarting.
        await self.cycle(100)

    def metadata(self):
        return dict(implementation=self.implementation, case_id=self.spec['id'],
            output_mode=self.spec['output_mode'], delay_ps=self.program['delay_ps'],
            width_ps=self.program['width_ps'], requested_driver='complete_fix',
            core_period_ps=self.core_period_ps, controller_quantum_ps=50_000,
            bus_half_period_clocks=100, query_quantum_clocks=100, query_count=1000,
            pin_mapping=[6, 4, 1, 7], event_pin=1, uart_pin=3,
            uart_program_words=self.uart_words, uart_program_sha256=image_sha(self.uart_words, self.word_bits),
            uart_payload_hex=b'IRQ READY\r\n'.hex(), uart_bit_period_ps=6_400_000,
            armed_ps=self.armed_ps, arm_completed_ps=self.arm_completed_ps,
            socket_ready_ps=self.socket_ready_ps, readiness_rpc_ps=self.ready_rpc_ps,
            uart_observation_origin_ps=self.uart_origin, uart_observation_end_ps=now(),
            prearmed_before_rpc=self.prearmed_before_rpc, isolated=self.isolated,
            program_bits_per_word=self.word_bits)

    def save(self, filename='observations.json'):
        requests = [entry for entry in self.rpc if entry['direction'] == 'request']
        if (filename == 'observations.json' and not self.finished and self.failure is None and requests
                and requests[-1]['payload'].get('op') == 'irq'
                and sum(entry['payload'].get('op') == 'irq' for entry in requests) % 25):
            return
        self.record(force=True)
        payload = dict(schema='preinit-full-linux-observations-v1', implementation=self.implementation,
            condition=self.condition, finished=self.finished, failure=self.failure,
            armed_ps=self.armed_ps, arm_completed_ps=self.arm_completed_ps, end_ps=now(),
            core_period_ps=self.core_period_ps, controller_quantum_ps=50_000,
            program_words=self.program_words, program_sha256=image_sha(self.program_words, self.word_bits),
            program=self.program, metadata=self.metadata(),
            pin_rows=self.pin_rows, transfers=self.transfers, rpc=self.rpc,
            peer_events=self.target.events, model_initial=self.model_initial,
            model_final=self.target.state(), guest_summary=self.guest_summary, end_status=self.status(),
            limits=['Full Linux execution requires separate boot-binary and console checks.',
                    'Ideal digital MCP peer; no analog, board, SDF or silicon result.',
                    'Guest CPU/IPC waiting advances no RTL time; controller/query quantum is 50ns.',
                    'Later guest ARM RPC checks readiness only; all chip programming precedes Linux configuration.'])
        (self.output/filename).write_text(json.dumps(payload, indent=2)+'\n')


@cocotb.test()
async def linux_kernel_bridge(dut):
    output = Path(os.environ['LINUX_OUTPUT'])
    output.mkdir(parents=True, exist_ok=True)
    path = Path(os.environ['LINUX_BRIDGE_SOCKET'])
    if path.exists():
        raise RuntimeError('refusing existing socket')
    sim = PreinitSimulation(dut, output)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.settimeout(float(os.environ.get('LINUX_RPC_TIMEOUT', '360')))
    connection = None
    try:
        await sim.initialize()
        server.bind(str(path))
        server.listen(1)
        sim.socket_ready_ps = now()
        (output/'socket-ready.json').write_text(json.dumps(dict(socket=str(path), t_ps=now(),
            prearmed=True, armed_ps=sim.armed_ps, arm_completed_ps=sim.arm_completed_ps))+'\n')
        connection, _ = server.accept()
        connection.settimeout(float(os.environ.get('LINUX_RPC_TIMEOUT', '360')))
        buffer = b''
        last_id = -1
        for _ in range(4096):
            while b'\n' not in buffer:
                received = connection.recv(65536)
                if not received:
                    raise EOFError('guest disconnected before finish')
                buffer += received
                if len(buffer) > 1024*1024:
                    raise ValueError('RPC input exceeds limit')
            raw, buffer = buffer.split(b'\n', 1)
            request = json.loads(raw)
            identifier = request.get('id')
            if type(identifier) is not int or identifier <= last_id:
                raise ValueError('RPC id must strictly increase')
            last_id = identifier
            sim.rpc.append(dict(t_ps=now(), direction='request', payload=request))
            operation = request.get('op')
            if operation == 'xfer':
                data = await sim.transfer(request['msgs'])
                response = dict(id=identifier, status=len(data), data=data, irq=int(sim.target.irq_low))
            elif operation == 'arm':
                await sim.arm(request['condition'])
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            elif operation == 'irq':
                await sim.cycle(100)
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            elif operation == 'finish':
                if sim.condition is None:
                    raise ValueError('finish before readiness RPC')
                sim.guest_summary = request.get('summary')
                sim.finished = True
                response = dict(id=identifier, status=0, irq=int(sim.target.irq_low))
            else:
                raise ValueError('unknown RPC operation')
            sim.rpc.append(dict(t_ps=now(), direction='reply', payload=response))
            sim.save()
            connection.sendall((json.dumps(response, separators=(',', ':'))+'\n').encode())
            if sim.finished:
                break
        else:
            raise RuntimeError('RPC request count exceeded bound')
    except BaseException as error:
        sim.failure = repr(error)
        raise
    finally:
        try:
            try:
                sim.save()
            except Exception as save_error:
                if sim.failure is None:
                    raise
                # An unresolved startup pin must not replace the original
                # initialization exception with a secondary observer error.
                failure = dict(primary_error=sim.failure,
                               observation_save_error=repr(save_error), t_ps=now())
                cocotb.log.warning('Unable to save failed startup observations: %s', failure)
                try:
                    (output/'startup-failure.json').write_text(json.dumps(failure, indent=2)+'\n')
                except OSError as file_error:
                    cocotb.log.warning('Unable to retain startup failure file: %s', file_error)
        finally:
            if connection is not None:
                connection.close()
            server.close()
            if path.exists():
                path.unlink()
    assert sim.finished and sim.failure is None


@cocotb.test(stage=1)
async def isolated_uart_reference(dut):
    output = Path(os.environ['LINUX_OUTPUT'])
    busy = json.loads((output/'observations.json').read_text())
    if not busy['finished'] or busy['failure'] is not None:
        raise AssertionError('isolated reference requires completed busy execution')
    sim = PreinitSimulation(dut, output)
    sim.isolated = True
    await sim.initialize()
    duration = busy['end_ps']-busy['armed_ps']
    remaining = sim.armed_ps+duration-now()
    if remaining < 0 or remaining % 50_000:
        raise AssertionError('isolated duration is not a complete controller quantum')
    await sim.cycle(remaining//50_000)
    sim.finished = True
    sim.save('uart-isolated.json')
