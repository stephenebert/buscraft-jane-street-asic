"""Host orchestration of preloaded routines through the documented loader.

The transport supplies async command(), advance_to_pause() and read_rx(), plus
status(). command() waits for the matching ACK; status reads may be delayed.
No program memory is rewritten while the engine is running or paused. Real
transports need their own deadlines and fault recovery; these helpers do not
provide an independent host-failure watchdog.
"""


class DebugTransferError(RuntimeError):
    pass


class ProtocolHost:
    def __init__(self, transport, labels):
        self.transport, self.labels = transport, labels
        self.transfers = 0
        self.waits = 0

    def check_status(self):
        status = self.transport.status()
        if status["error"]:
            raise DebugTransferError("loader rejected a host request")
        if status["fault"]:
            raise DebugTransferError("programmable engine faulted")
        return status

    async def staged(self, control, value):
        self.check_status()
        await self.transport.command(1, value)
        self.check_status()
        await self.transport.command(3, control)
        self.check_status()

    async def routine(self, name, *, value=None, count=None):
        if not self.check_status()["paused"]:
            raise DebugTransferError("debug helper requires a paused engine")
        if value is not None:
            await self.staged(6, value)
        if count is not None:
            await self.staged(8, count)
        await self.staged(7, self.labels[name])
        await self.transport.command(3, 5)
        status = self.check_status()
        # A real host may read status after a short helper has already paused.
        # Rejected RESUME requests set loader error, which is checked above.
        if not status["running"]:
            raise DebugTransferError("debug helper did not resume")
        await self.transport.advance_to_pause(2000)
        self.check_status()

    async def write_bits(self, value, count):
        if (isinstance(count, bool) or not isinstance(count, int) or
                not 1 <= count <= 64):
            raise ValueError("bit count must be an integer from 1 through 64")
        if (isinstance(value, bool) or not isinstance(value, int) or
                not 0 <= value < (1 << count)):
            raise ValueError("value must fit the requested bit count")
        for shift in range(0, count, 8):
            width = min(8, count - shift)
            await self.routine("swd_tx", value=(value >> shift) & 255, count=width)

    async def read_bits(self, count):
        if (isinstance(count, bool) or not isinstance(count, int) or
                not 1 <= count <= 64):
            raise ValueError("bit count must be an integer from 1 through 64")
        value = 0
        for shift in range(0, count, 8):
            width = min(8, count - shift)
            await self.routine("swd_rx", count=width)
            # Right-shift receive leaves a short word in the high RX bits.
            value |= (await self.transport.read_rx()) >> (8 - width) << shift
        return value

    async def turnaround(self):
        await self.routine("swd_release")

    async def line_reset(self):
        # This fixture assumes the port is already in SWD mode.
        await self.write_bits((1 << 51) - 1, 51)
        await self.write_bits(0, 8)

    async def transfer(self, ap, read, address, value=0, retries=3):
        if address not in (0, 4, 8, 12):
            raise ValueError("SWD encodes address bits 3:2 only")
        if (isinstance(value, bool) or not isinstance(value, int) or
                not 0 <= value <= 0xFFFFFFFF):
            raise ValueError("SWD data must be an unsigned 32-bit value")
        if (isinstance(retries, bool) or not isinstance(retries, int) or
                not 0 <= retries <= 255):
            raise ValueError("retries must be an integer from 0 through 255")
        request = [1, int(ap), int(read), (address >> 2) & 1,
                   (address >> 3) & 1]
        request += [sum(request[1:]) & 1, 0, 1]
        header = sum(bit << index for index, bit in enumerate(request))
        for attempt in range(retries + 1):
            self.transfers += 1
            await self.write_bits(header, 8)
            await self.turnaround()
            ack = await self.read_bits(3)
            if ack != 1:
                await self.turnaround()
                if ack == 2 and attempt < retries:
                    self.waits += 1
                    continue
                raise DebugTransferError("SWD ACK {:03b}".format(ack))
            if read:
                data = await self.read_bits(32)
                parity = await self.read_bits(1)
                await self.turnaround()
                await self.write_bits(0, 1)
                if parity != bin(data).count("1") % 2:
                    raise DebugTransferError("SWD read parity mismatch")
                return data
            await self.turnaround()
            await self.write_bits(value & 0xFFFFFFFF, 32)
            await self.write_bits(bin(value).count("1") % 2, 1)
            await self.write_bits(0, 1)
            return None
        raise AssertionError("unreachable retry exit")

    async def read_word(self, address):
        await self.transfer(True, False, 4, address)
        await self.transfer(True, True, 12)  # AP reads are posted.
        return await self.transfer(False, True, 12)

    async def write_word(self, address, value):
        await self.transfer(True, False, 4, address)
        await self.transfer(True, False, 12, value)
        await self.transfer(False, True, 12)  # Drain the AP write.

    async def prearm(self, expected_idcode=0x2BA01477):
        """Bring up the declared AP0 target, assuming SWD mode is selected.

        This is fixture-specific debug access, not general STM32 bring-up.
        Set expected_idcode=None to omit only the identity comparison.
        """
        await self.line_reset()
        idcode = await self.transfer(False, True, 0)
        if expected_idcode is not None and idcode != expected_idcode:
            raise DebugTransferError("unexpected DP IDCODE {:08x}".format(idcode))
        await self.transfer(False, False, 4, 0x50000000)
        for _ in range(8):
            if await self.transfer(False, True, 4) & 0xA0000000 == 0xA0000000:
                break
        else:
            raise DebugTransferError("debug power-up timed out")
        await self.transfer(False, False, 8, 0)
        await self.transfer(True, False, 0, 0x23000002)
        await self.write_word(0xE000EDF0, 0xA05F0001)
        if await self.read_word(0xE000EDF0) & (1 << 17):
            raise DebugTransferError("target did not confirm running during prearm")
        # The first transfer after the I2C boundary can request halt directly.
        await self.transfer(True, False, 4, 0xE000EDF0)

    async def halt_inspect_resume(self, ram_address=0x20000000):
        await self.transfer(True, False, 12, 0xA05F0003)
        await self.transfer(False, True, 12)
        for _ in range(8):
            if await self.read_word(0xE000EDF0) & (1 << 17):
                break
        else:
            raise DebugTransferError("halt confirmation timed out")
        value = await self.read_word(ram_address)
        await self.write_word(0xE000EDF0, 0xA05F0001)
        for _ in range(8):
            if not await self.read_word(0xE000EDF0) & (1 << 17):
                return value
        raise DebugTransferError("resume confirmation timed out")
