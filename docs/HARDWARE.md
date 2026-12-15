# Carbon hardware

Blank means not measured yet. Don't design around a "from notes" number until it's measured.

## Parts on hand
| Part | Size (mm) | Weight (g) | Notes |
|---|---|---|---|
| Teensy 4.1 | | | Flight computer |
| BNO08X IMU | | | I2C 0x4B (0x4A fallback). Bench-tested |
| BMP580 barometer | | | I2C 0x47. Bench-tested |
| INA219 power monitor | | | I2C 0x40. 3.2 A and 26 V max: **never in the fan's power path** |
| GY-GPS6MV2 GPS (NEO-6M class) | | | Serial1, 9600 baud. Bench-tested |
| 90 mm EDF | | | 1450 KV (from notes) |
| Flycolor 120A ESC | | | 5 V output reads 5.08 V; its current rating is not checked |
| 6S LiPo, 3300 mAh | | | Turnigy Graphene (from notes) |
| 6S charger | n/a | n/a | |
| 4x MG90S servos | | | Model from notes. Not tested |
| 4x carbon fibre legs | 10 OD x 500 (from notes) | | |
| microSD card | n/a | | Not tested |
| Lora611PRO radios | | | See below |
| **Total** | | | Notes say 1.53 kg, not measured |

## Radio check
The old code wanted RFM95W (SPI), which is why these were called the wrong type. The Lora611PRO talks over plain serial instead, and is sold in TTL, RS232 and RS485 versions and several frequencies.

- [ ] How many are there?
- [ ] Marked **TTL**? (RS232 and RS485 versions won't connect straight to the Teensy)
- [ ] Marked **915 MHz**?
- [ ] Antennas included? (never transmit without one)

All yes, with two of them: use them, with a 3.3 V USB-serial adapter on the laptop. Any no: get a 915 MHz SiK telemetry radio pair.

## To get
- [ ] Downward distance sensor (TF-Luna or similar)
- [ ] Resistors for battery sensing: 100k and 10k
- [ ] Removable arming plug for the battery lead
- [ ] LiPo bag, safety glasses, tether rope
- [ ] M2 and M3 screws, heat-set inserts, PETG
- [ ] 3.3 V USB-serial adapter, or the SiK pair (after the radio check)
- [ ] Separate 5 V supply for the servos, only if the ESC's is too weak

Bench tools needed: soldering station, multimeter, calipers, scale that reads to 5 kg.

## Pins (Teensy 4.1)
| Signal | Pin | Status |
|---|---|---|
| Servo N / E / S / W | 2 / 3 / 4 / 5 | In the code, never run with servos |
| ESC | 6 | Bench-tested up to 1200 µs |
| I2C SDA / SCL | 18 / 19 | In use |
| GPS RX / TX | 0 / 1 (Serial1) | In use |
| Battery voltage divider | not chosen | Planned |
| Radio | not chosen | Planned |
| Distance sensor | not chosen | Planned |

## Measured results
| Date | Test | Result |
|---|---|---|
| Nov 2026 | ESC and fan, capped ramp | No movement at 1150 µs, starts turning at 1200 µs |
