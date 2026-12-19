# Orbit 64

Orbit 64 is an 8 × 8 LED display with one output per LED. Eight cascaded 74HC595 shift registers hold the pattern between updates. The board needs an external controller and a regulated 5 V supply.

![Orbit 64 rendered in KiCad](orbit.png)

Open [Orbit64.kicad_pro](Orbit64.kicad_pro) in KiCad 10. In PCB Editor, press **Alt+3** for the 3D viewer. To follow a channel, find **U1 pin 15** on the [schematic](Orbit64.kicad_sch). Follow **PIX01** through **R1** to **D1**, then highlight the same net in the [board layout](Orbit64.kicad_pcb).

## Board layout

The 177.8 × 132.08 mm board has four 3.2 mm mounting holes. The LEDs sit on 12.7 mm centers. The outer copper layers and In2.Cu and In3.Cu carry signals. In1.Cu is ground and In4.Cu distributes 5 V.

| Part | Quantity | Purpose |
| --- | ---: | --- |
| U1–U8 | 8 | 74HC595 shift registers in DIP-16 packages |
| D1–D64 | 64 | 5 mm red LEDs |
| R1–R64 | 64 | 2.2 kΩ LED series resistors |
| R65–R66 | 2 | 10 kΩ pull-ups on output enable and clear |
| C1–C8 | 8 | 100 nF local bypass capacitors |
| C9 | 1 | 10 µF polarized supply capacitor |
| J1, J2 | 2 | Seven-pin headers on 2.54 mm centers |

## Controller interface

Pin 1 is at the top of each header with the title upright. J1 and J2 share the same power rails and control lines.

| Pin | J1 input | J2 link |
| ---: | --- | --- |
| 1 | +5 V | +5 V |
| 2 | GND | GND |
| 3 | Serial data in | Serial data out from U8 |
| 4 | Shift clock | Shift clock |
| 5 | Latch clock | Latch clock |
| 6 | OE_N, low enables outputs | OE_N |
| 7 | CLR_N, low clears the shift register | CLR_N |

Keep OE_N high and CLR_N high while loading the initial pattern. Send the U8 byte first and U1 last, most significant bit first. Clock each bit in on the rising edge of CLK. Pulse LAT high to update all outputs, then drive OE_N low. Clearing the shift register takes a latch pulse to update the visible pattern.

Rows A–H run top to bottom. Columns 1–8 run left to right. Each byte covers two rows, with bits 0–3 on the upper row and bits 4–7 on the lower. In each half, bits advance from the outer edge toward the center.

| Rows | Left half, columns 1 → 4 | Right half, columns 8 → 5 |
| --- | --- | --- |
| A, B | U1 | U8 |
| C, D | U2 | U7 |
| E, F | U3 | U6 |
| G, H | U4 | U5 |

For example, sending `01 00 00 00 00 00 00 01` in hexadecimal should light only the two top corners, D1 and D8.

## Verification and limits

This is a custom design study for the repository. The MCP regulator generator does not generate this panel. See the [TI SN74HC595 datasheet](https://www.ti.com/lit/ds/symlink/sn74hc595.pdf) for timing, input thresholds and output ratings.

The hardware has not been built or tested. Review logic levels, total current, connector polarity, clock integrity and your fabricator's six-layer stackup before ordering. The board includes no controller or voltage regulator.
