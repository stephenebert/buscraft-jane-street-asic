## How it works

Buscraft has four independently programmable engines. Each has a 512-word instruction SRAM. They share a 512-word data SRAM and eight protocol pins. Each engine has a 16-bit arithmetic register and CRC lane. The 50 MHz clock gives each engine one shared-memory slot every four cycles.

## How to test

Use the public loader. Command 3 with nibble E selects engines 0 and 1 and nibble F selects engines 2 and 3. UI3 selects the engine within a bank. After reset, allow 512 active clocks for the shared memory to clear. Read all six identity words on each engine before loading firmware. Diagnostic commands 0x20 through 0x25 must return 0xBCF1, 0x0101, 0x0007, 0x03FF, 0x0200 and 0x0701. Load each program and read it back before starting the engines. Assign each protocol output to a single engine. Other engines can observe the same pins.

## External hardware

External connections depend on the programs. The sensor example uses UIO0 for the incoming HX711 clock and UIO1 for the outgoing sample. Release the controller's output enables on pins driven by the project.
