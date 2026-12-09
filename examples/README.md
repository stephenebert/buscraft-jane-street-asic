# Buscraft firmware examples

Start with [one Modbus register](build7/README.md). Send a bad request between two good ones and check that the counter advances only on the good requests.

To use all four engines, [watch a scale sensor while forwarding SPI to UART](build7/bridge/) or [run CAN, LIN and SMBus together](build7/buses/). The [build guide](../docs/build-and-bringup.md) gives the simulator commands.
