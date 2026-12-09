"""Earliest permitted host transactions; top-level pins only."""

import cocotb

from test_programmable_output import Pins


@cocotb.test()
async def host_request_at_reset_release_boundary(dut):
    cases = 0
    for idle_edges in (0, 1, 7):
        for command, data in ((0, 63), (1, 14), (2, 0), (3, 1)):
            pins = Pins(dut)
            await pins.cycle(2)
            # Data is stable through both release edges. REQ stays at zero.
            pins.command_code, pins.data = command, data
            dut.rst_n.value = 1
            await pins.cycle()
            assert int(dut.uio_oe.value) == 0
            await pins.cycle()
            assert int(dut.uio_oe.value) == 8
            assert pins.status()["ack"] == 0
            await pins.cycle(idle_edges)
            # The first permitted toggle is after the second rising edge.
            pins.request = 1
            await pins.cycle(2)
            assert pins.status()["ack"] == 0
            await pins.cycle()
            assert pins.status()["ack"] == 1
            if command == 0:
                await pins.command(1, 0)
                await pins.command(2, 0)
                await pins.load({0: 0x303F})
                await pins.start()
                await pins.finish()
                assert pins.status()["done"] and not pins.status()["fault"]
            elif command == 1:
                await pins.command(2, 0x10)
                await pins.load({1: 0})
                await pins.start()
                await pins.finish()
                assert pins.protocol_output == 14 and pins.status()["done"]
            elif command == 2:
                assert pins.status()["error"]
                assert not pins.status()["running"]
            else:
                assert pins.status()["running"]
                await pins.cycle()
                assert pins.status()["fault"] and not pins.status()["running"]
            cases += 1
            print(f"HOST_BOUNDARY command={command} idle_edges={idle_edges} PASS", flush=True)
    assert cases == 12
