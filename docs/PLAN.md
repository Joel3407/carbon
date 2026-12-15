# Carbon build plan

The source of truth for what to build next. Written 15 Dec 2026.

**Now: v1.0, phase 1 (Measure).**

| Version | Vehicle | Goal |
|---|---|---|
| v1 | EDF (electric ducted fan), thrust vanes | Hover, land, then fly waypoints from my own control software |
| v2 | Hybrid rocket motor, bigger airframe | Own plan, written after v1.3 |
| v3 | Liquid rocket engine | Own plan, written after v2 flies |

## How this plan works
- Each phase ends with a test. Don't start the next phase until it passes (phase 7 is software only and can run alongside others).
- When a test passes, tick it and write the result and date under it.
- Tag releases in git: `v1.0`, `v1.1` and so on. Airframe parts carry the version they were printed for.

## Fix before flight
- [ ] **Battery sensing.** Never run fan current through the INA219: the board is rated for 3.2 A and the ESC is a 120 A unit. The battery goes straight to the ESC. Read battery voltage through a 100k/10k divider into a Teensy analog pin (25.2 V full = about 2.3 V at the pin).
- [ ] **PID reset glitch.** `reset_pid()` sets `prev_measured` to 0, so the first tick after entering HOVER or LANDING sees a fake altitude jump and cuts throttle by about 540 µs for one tick. Yaw has the same fault. Start from the current reading.
- [ ] **No wireless kill.** All commands need the USB cable. Needs a radio kill and an automatic action when the link drops.
- [ ] **Abort always cuts the motor.** Fine on a tether; from a free hover it means a fall. Decide per cause: kill and tilt cut the motor, low battery and lost link should land.
- [ ] **Height at 1 m.** The barometer alone isn't good enough, least of all in fan wash. Add a downward distance sensor.
- [ ] Yaw PID doesn't wrap at 180°.
- [ ] Altitude filter uses body-frame acceleration; rotate it to world frame.
- [ ] `ROLL_SIGN`, `PITCH_SIGN` and vane mixing never checked on real servos.
- [ ] `HOVER_BASE_US` is a guess until the thrust test.

Design note: a battery on top does not make the vehicle self-stabilising. It does put the centre of mass further from the vanes, which gives them more leverage. The software does all the balancing.

## v1.0: free hover and land
**Done when:** it takes off untethered, holds about 1 m for 20 s, and lands itself.

### 1. Measure
- [ ] Caliper and weigh every part: fan, ESC, battery, servos, servo horns, legs, Teensy, each sensor board
- [ ] Fill in [HARDWARE.md](HARDWARE.md), including the weight budget
- [ ] Check the Lora611PRO radios: TTL or RS232/RS485, frequency, antennas
- **Passes when:** every part has a size and a weight.

### 2. Vane rig
- [ ] CAD and print a rig for one servo and vane, then four
- [ ] Servo test mode in the firmware (fan locked out)
- [ ] Fix the PID reset, yaw wrap and world-frame acceleration
- [ ] Set the axis signs and vane mixing
- **Passes when:** tilting the board makes every vane move the correcting way.

### 3. Thrust test
- [ ] CAD and print a stand that holds the fan down on a scale
- [ ] SD logging and battery voltage sensing
- [ ] Stepped throttle test mode with a hard time limit
- [ ] Record thrust, voltage and throttle at each step
- **Passes when:** there's a thrust curve, and full thrust is at least 1.3x the weight budget.

Old notes say 1.53 kg and a thrust-to-weight of 1.57, so about 2.4 kg of thrust. Neither number has been measured.

### 4. Airframe
- [ ] CAD: fan mount and duct, 4 servo mounts, 4 vanes, 4 leg mounts, battery tray, electronics plate
- [ ] Print, fit, assemble, weigh
- **Passes when:** it's assembled, within the weight budget, and survives a 30 cm drop (battery out).

### 5. Wiring
- [ ] Wiring diagram in HARDWARE.md
- [ ] Move from breadboard to perfboard
- [ ] Sensor self-test at boot
- **Passes when:** all sensors read correctly with the fan running.

### 6. Radio and height
- [ ] Two-way radio: telemetry down, commands up
- [ ] Kill command and lost-link action
- [ ] Distance sensor blended into the height estimate
- [ ] GPS in the logs and telemetry (it doesn't steer in v1.0)
- **Passes when:** the kill works 20 times out of 20, and height is within 5 cm when moved by hand.

### 7. Control (software only)
- [ ] Split control, estimation and the state machine out of `src/main.cpp` so they run on a laptop
- [ ] Laptop tests and a simple simulation using the measured weight and thrust
- [ ] Inner loop on gyro rate, outer loop on angle
- **Passes when:** the simulated hover recovers from a 10° tilt.

### 8. Tethered hover
- [ ] Check Transport Canada's rules for tethered and self-flying tests
- [ ] Tether rig, flight checklist
- [ ] Tune from logs, one change at a time
- **Passes when:** 3 tethered hovers in a row, 20 s each, tilt under 5°.

### 9. Free hover
- [ ] Drone registration and pilot certificate, if flying outdoors
- [ ] Fly it
- **Passes when:** 1 m for 20 s, and it lands itself. Tag `v1.0`.

## Safety, every powered test
- Fan strapped down or tethered. Glasses on. Nobody beside or under it.
- Battery plugged in last, unplugged first. One person does nothing but the kill.
- Never power the Teensy from USB and the ESC at the same time until its VUSB link is cut or the ESC's 5 V lead is isolated.
- Flash only with the battery unplugged.

## Legal
At 250 g or more, Canada requires [registration and a drone pilot certificate](https://tc.canada.ca/en/aviation/drone-safety/learn-rules-you-fly-your-drone/flying-your-drone-safely-legally). How the rules treat tethered, indoor and self-flying tests is **not confirmed yet**; check before phase 8.

## After v1.0
- **v1.1 Position hold:** better GPS and/or an optical flow sensor. The NEO-6M isn't precise enough.
- **v1.2 Control software:** a local web app with a map, click-to-set waypoints, live telemetry, flight replay and abort. Python and FastAPI. Replaces the matplotlib viewer.
- **v1.3 Waypoint flights.**
- **v1.4 Own circuit board** in KiCad, replacing the perfboard.

## Later versions
**v2, hybrid.** Carries over: flight computer, radio, control software, test habits. New: throttling, steering in hot exhaust, the airframe. Order: mentor and legal route through a Canadian rocketry club, static firings on a stand, then a tethered vehicle.

**v3, liquid.** Pressure-fed first because it has fewer moving parts; electric pumps later. An engine test stand comes long before a vehicle.
