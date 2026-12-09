# Two active engines, one malformed I²S input

Scope fixed before firmware. Supplementary to the catalogue grading. Run at 50 MHz
without acceleration, using the frozen loader, assembler, RTL and hosted Build 7
functional netlist. Compare every recorded pin event across models.

* The peer sends five stereo I²S frames with 16-bit slots at 1.5625 MHz SCK.
  Use MSB first and change WS one clock before the following MSB. See
  [NXP UM11732 §3](https://www.nxp.com/docs/en/user-manual/UM11732.pdf).
  For this fixed-width application, require 16 clocks of WS low. Move its rising
  edge one bit early in frame 2 and one bit late in frame 4. Keep the SD and
  SCK streams identical to a separate clean control.
* The first engine must echo the received left sample on a diagnostic pin
  for all clean frames and frames 1, 3 and 5 under injection. Require one
  distinct error indication per malformed slot with no sample emitted and
  successful reception on the very next frame, with no loader intervention.
* A second engine must send repeated 11-bit DAC B writes on disjoint pads
  during both faults. Check data at falling CLK and latch at falling LOAD,
  LDAC low, per [TI SLAS081E](https://www.ti.com/lit/ds/symlink/tlc5620.pdf).
  Require identical timestamps, levels and drive enables on all four DAC pins
  throughout both captures. Reject missing or extra transactions and altered
  output traces. Fail on contention or any unexpected drive.
* These checks concern one fixed left-slot profile and digital commands. I²S
  permits other slot lengths. Right-channel validation, analog conversion,
  missing clocks, physical timing and recovery after arbitrary faults are out of scope.
