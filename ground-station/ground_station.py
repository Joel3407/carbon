#!/usr/bin/env python3
"""
EDF HOPPER GROUND STATION

Receives binary telemetry from the Teensy's second USB serial port
(SerialUSB1) and displays:
- Real-time plots (attitude, altitude, throttle, battery)
- Status text

Receive-only: there is no command uplink. The firmware does not read
SerialUSB1; flight commands (a/d/t/l/x/r/s) are typed on the Teensy's first
USB serial port (e.g. the PlatformIO serial monitor).

Frame format (little-endian, 24 bytes, sent at 10 Hz by send_telemetry()):
    0xAA 0x55 | state u8 | roll f32 | pitch f32 | altitude f32 |
    throttle f32 (0..1) | vbat f32 | XOR checksum of the 21 payload bytes
Frames that fail the checksum are dropped silently and the reader re-syncs.

Requirements:
    pip install -r requirements.txt

Usage:
    python ground_station.py /dev/ttyACM1  (Linux/Mac)
    python ground_station.py COM3          (Windows)

Author: Joel Boese
"""

import serial
import struct
import time
import csv
import os
from datetime import datetime
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from collections import deque
import sys
import threading

# ==================== CONFIGURATION ====================

BAUD_RATE = 115200  # Ignored by Teensy USB serial, but pyserial needs a value

SYNC = b'\xaa\x55'
PAYLOAD_SIZE = 21                                # state u8 + 5 x float32
FRAME_SIZE = len(SYNC) + PAYLOAD_SIZE + 1        # sync + payload + XOR = 24
MAX_BUFFER = FRAME_SIZE * 50                     # cap for runaway garbage

NO_BATTERY_V = 5.0   # below this, treat as "no battery connected"
MIN_SAFE_V = 19.8

# Telemetry rate sent by the firmware (send_telemetry(), TELEM_PERIOD_MS = 100)
TELEMETRY_HZ = 10

# Link health thresholds (seconds since last good frame)
STALE_AFTER = 1.5
LOST_AFTER = 5.0
RATE_WINDOW = 1.0

# Plot history length (seconds)
HISTORY_TIME = 30

# Session logs live next to this script
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')

# State names
STATE_NAMES = {
    0: "PREFLIGHT",
    1: "ARMED",
    2: "TAKEOFF",
    3: "HOVER",
    4: "LANDING",
    5: "LANDED",
    6: "ABORT"
}

# ==================== DATA STORAGE ====================

class SessionLogger:
    """Writes every received telemetry row to a timestamped CSV, flushed per row."""

    COLUMNS = ['wall_time', 'elapsed_s', 'state', 'roll', 'pitch',
               'altitude', 'throttle', 'voltage']

    def __init__(self, log_dir=LOG_DIR):
        os.makedirs(log_dir, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.path = os.path.join(log_dir, f'session_{stamp}.csv')
        suffix = 1
        while os.path.exists(self.path):
            self.path = os.path.join(log_dir, f'session_{stamp}_{suffix}.csv')
            suffix += 1
        self.file = None
        self.writer = None
        self.closed = False
        self.lock = threading.Lock()

    def _open(self):
        # Defer creating the file until the first packet arrives
        self.file = open(self.path, 'w', newline='')
        self.writer = csv.writer(self.file)
        self.writer.writerow(self.COLUMNS)
        self.file.flush()

    def log(self, wall_time, elapsed, state, roll, pitch, altitude,
            throttle, voltage):
        wall = datetime.fromtimestamp(wall_time).isoformat(timespec='milliseconds')
        with self.lock:
            if self.closed:
                return
            if self.file is None:
                self._open()
            self.writer.writerow([
                wall,
                f'{elapsed:.3f}',
                state,
                f'{roll:.4f}',
                f'{pitch:.4f}',
                f'{altitude:.4f}',
                f'{throttle:.5f}',
                f'{voltage:.3f}',
            ])
            self.file.flush()

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            if self.file is not None and not self.file.closed:
                self.file.flush()
                self.file.close()


class TelemetryData:
    """Stores incoming telemetry with time history"""
    
    def __init__(self, maxlen=(HISTORY_TIME + 1) * TELEMETRY_HZ):  # ~31 s at 10 Hz
        self.time = deque(maxlen=maxlen)
        self.state = deque(maxlen=maxlen)
        self.roll = deque(maxlen=maxlen)
        self.pitch = deque(maxlen=maxlen)
        self.altitude = deque(maxlen=maxlen)
        self.throttle = deque(maxlen=maxlen)
        self.voltage = deque(maxlen=maxlen)
        
        self.start_time = time.time()
        self.packet_count = 0
        self.last_update = 0
        self.packet_times = deque(maxlen=200)
        self.bad_frames = 0
        self.serial_error = False
        self.logger = None
        
    def add_packet(self, state, roll, pitch, altitude, throttle, voltage):
        """Add new telemetry packet"""
        now = time.time()
        current_time = now - self.start_time
        
        self.time.append(current_time)
        self.state.append(state)
        self.roll.append(roll)
        self.pitch.append(pitch)
        self.altitude.append(altitude)
        self.throttle.append(throttle)
        self.voltage.append(voltage)
        
        self.packet_count += 1
        self.last_update = now
        self.packet_times.append(now)

        if self.logger is not None:
            self.logger.log(now, current_time, state, roll, pitch,
                            altitude, throttle, voltage)

    def rate_hz(self, now=None):
        """Live packet rate over the last RATE_WINDOW seconds."""
        if now is None:
            now = time.time()
        recent = [t for t in list(self.packet_times) if now - t <= RATE_WINDOW]
        if len(recent) < 2:
            return 0.0
        span = recent[-1] - recent[0]
        if span <= 0:
            return 0.0
        return (len(recent) - 1) / span

    def link_state(self, now=None):
        """Return LIVE, STALE or LOST based on frame age and serial health."""
        if now is None:
            now = time.time()
        if self.serial_error:
            return 'LOST'
        if self.last_update == 0:
            return 'LOST'
        age = now - self.last_update
        if age > LOST_AFTER:
            return 'LOST'
        if age > STALE_AFTER:
            return 'STALE'
        return 'LIVE'

    def link_health(self, now=None):
        """Return (state, rate_hz) for the status line."""
        if now is None:
            now = time.time()
        return self.link_state(now), self.rate_hz(now)
        
    def get_arrays(self):
        """Convert deques to numpy arrays for plotting"""
        return {
            'time': np.array(self.time),
            'state': np.array(self.state),
            'roll': np.array(self.roll),
            'pitch': np.array(self.pitch),
            'altitude': np.array(self.altitude),
            'throttle': np.array(self.throttle),
            'voltage': np.array(self.voltage)
        }
        
    def get_latest(self):
        """Get most recent values"""
        if len(self.time) == 0:
            return None
            
        return {
            'time': self.time[-1],
            'state': self.state[-1],
            'roll': self.roll[-1],
            'pitch': self.pitch[-1],
            'altitude': self.altitude[-1],
            'throttle': self.throttle[-1],
            'voltage': self.voltage[-1]
        }

# Global data object
telemetry = TelemetryData()

# ==================== SERIAL COMMUNICATION ====================

def xor_checksum(payload):
    """XOR of all payload bytes (sync bytes excluded)"""
    cs = 0
    for b in payload:
        cs ^= b
    return cs

class FrameParser:
    """Incremental frame parser: feed raw bytes, get back decoded packets.

    Scans for the sync bytes, verifies the XOR checksum, and silently drops
    bad frames. After a bad checksum it skips one byte and rescans, so a real
    frame hidden inside the corrupt one is still found.
    """

    def __init__(self):
        self.buf = bytearray()
        self.bad_frames = 0

    def feed(self, data):
        self.buf.extend(data)
        packets = []

        while True:
            idx = self.buf.find(SYNC)
            if idx < 0:
                # Keep a trailing 0xAA: its 0x55 may arrive in the next read
                keep = 1 if self.buf.endswith(SYNC[:1]) else 0
                del self.buf[:len(self.buf) - keep]
                break
            del self.buf[:idx]               # drop garbage before sync
            if len(self.buf) < FRAME_SIZE:
                break                        # wait for the rest of the frame

            payload = self.buf[len(SYNC):FRAME_SIZE - 1]
            if xor_checksum(payload) != self.buf[FRAME_SIZE - 1]:
                self.bad_frames += 1
                del self.buf[:1]             # bad frame: re-sync after this sync
                continue

            state, roll, pitch, altitude, throttle, voltage = struct.unpack(
                '<B5f', payload)
            packets.append({
                'state': state,
                'roll': roll,
                'pitch': pitch,
                'altitude': altitude,
                'throttle': throttle,
                'voltage': voltage
            })
            del self.buf[:FRAME_SIZE]

        if len(self.buf) > MAX_BUFFER:
            del self.buf[:-FRAME_SIZE]
        return packets

def serial_reader_thread(port):
    """Background thread to read serial data"""
    global telemetry
    parser = FrameParser()

    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=0.1)
        print(f"Connected to {port}")

        while True:
            data = ser.read(max(1, ser.in_waiting))
            for pkt in parser.feed(data):
                telemetry.add_packet(
                    pkt['state'],
                    pkt['roll'],
                    pkt['pitch'],
                    pkt['altitude'],
                    pkt['throttle'],
                    pkt['voltage']
                )
            telemetry.bad_frames = parser.bad_frames

    except (serial.SerialException, OSError) as e:
        telemetry.serial_error = True
        print(f"Serial error: {e}")

# ==================== PLOTTING ====================

class RealtimePlotter:
    """Real-time telemetry plotting"""

    # Colorblind-safe palette
    ROLL_COLOR = '#d1495b'
    PITCH_COLOR = '#2e86ab'
    ALT_COLOR = '#2a9d8f'
    THROTTLE_COLOR = '#e9a23b'
    VOLTAGE_COLOR = '#7b6cd9'
    CANVAS = '#f7f7f5'

    # State badge colours: (face, edge, text)
    STATE_STYLES = {
        'PREFLIGHT': ('#e4e4e2', '#b5b5b0', '#333333'),
        'ARMED':     ('#fff3c4', '#e0b74a', '#6b4e00'),
        'TAKEOFF':   ('#d7f5dd', '#4ca66b', '#1c5b2e'),
        'HOVER':     ('#d7f5dd', '#4ca66b', '#1c5b2e'),
        'LANDING':   ('#dce9fb', '#5b8fd1', '#1f4472'),
        'LANDED':    ('#e4e4e2', '#b5b5b0', '#333333'),
        'ABORT':     ('#fbdada', '#d1495b', '#7a1522'),
    }

    def __init__(self, port=''):
        plt.rcParams['font.size'] = 10

        self.fig, self.axes = plt.subplots(
            3, 1, figsize=(11, 9), sharex=True,
            gridspec_kw={'height_ratios': [1, 1, 1]}
        )
        self.fig.patch.set_facecolor(self.CANVAS)
        try:
            self.fig.canvas.manager.set_window_title(f'EDF Hopper - {port}')
        except Exception:
            pass

        self.fig.suptitle('EDF HOPPER TELEMETRY', fontsize=13, fontweight='bold',
                          x=0.05, y=0.965, ha='left')

        # Top-right status badge (state / link / packets)
        self.badge_text = self.fig.text(
            0.95, 0.955, '', ha='right', va='center', fontsize=10,
            family='monospace',
            bbox=dict(boxstyle='round,pad=0.4', facecolor='#e4e4e2',
                      edgecolor='#b5b5b0', linewidth=1)
        )
        self._badge_style = None

        # Attitude plot
        self.ax_attitude = self.axes[0]
        self.ax_attitude.set_facecolor('white')
        self.line_roll, = self.ax_attitude.plot(
            [], [], color=self.ROLL_COLOR, label='Roll', linewidth=1.5)
        self.line_pitch, = self.ax_attitude.plot(
            [], [], color=self.PITCH_COLOR, label='Pitch', linewidth=1.5)
        self.ax_attitude.axhline(0, color='#888888', linewidth=0.8, alpha=0.5)
        self.ax_attitude.set_ylabel('Angle (deg)', fontsize=11)
        self.ax_attitude.set_title('Attitude', fontweight='bold', loc='left', fontsize=11)
        self.ax_attitude.legend(loc='upper right', frameon=False)
        self.ax_attitude.grid(True, alpha=0.15)
        self.ax_attitude.set_ylim(-45, 45)
        self.ax_attitude.set_yticks(range(-45, 46, 15))

        # Altitude & Throttle plot
        self.ax_altitude = self.axes[1]
        self.ax_altitude.set_facecolor('white')
        self.line_altitude, = self.ax_altitude.plot(
            [], [], color=self.ALT_COLOR, label='Altitude', linewidth=1.5)
        self.ax_altitude.set_ylabel('Altitude (m)', fontsize=11, color=self.ALT_COLOR)
        self.ax_altitude.tick_params(axis='y', labelcolor=self.ALT_COLOR)
        self.ax_altitude.set_title('Altitude & Throttle', fontweight='bold', loc='left', fontsize=11)
        self.ax_altitude.grid(True, alpha=0.15)
        self.ax_altitude.set_ylim(-1, 10)

        # Twin axis for throttle (shown in percent)
        self.ax_throttle = self.ax_altitude.twinx()
        self.line_throttle, = self.ax_throttle.plot(
            [], [], color=self.THROTTLE_COLOR, label='Throttle', linewidth=1.5)
        self.ax_throttle.set_ylabel('Throttle (%)', fontsize=11, color=self.THROTTLE_COLOR)
        self.ax_throttle.tick_params(axis='y', labelcolor=self.THROTTLE_COLOR)
        self.ax_throttle.set_ylim(0, 120)

        self.ax_altitude.legend(
            [self.line_altitude, self.line_throttle],
            [self.line_altitude.get_label(), self.line_throttle.get_label()],
            loc='upper right', frameon=False
        )

        # Battery voltage plot
        self.ax_voltage = self.axes[2]
        self.ax_voltage.set_facecolor('white')
        self.line_voltage, = self.ax_voltage.plot(
            [], [], color=self.VOLTAGE_COLOR, linewidth=1.5)
        self.ax_voltage.set_xlabel('Time (s)', fontsize=11)
        self.ax_voltage.set_ylabel('Voltage (V)', fontsize=11)
        self.ax_voltage.set_title('Battery Voltage', fontweight='bold', loc='left', fontsize=11)
        self.ax_voltage.grid(True, alpha=0.15)
        self.ax_voltage.axhline(y=MIN_SAFE_V, color='#d1495b', linestyle='--',
                                linewidth=1.2, alpha=0.8)
        self.safe_label = self.ax_voltage.text(
            0.995, MIN_SAFE_V, f'Min safe {MIN_SAFE_V:.1f} V',
            transform=self.ax_voltage.get_yaxis_transform(),
            ha='right', va='bottom', fontsize=9, color='#d1495b'
        )

        # Footer status band, outside the plots
        self.status_text = self.fig.text(
            0.05, 0.03, '', fontsize=10, family='monospace',
            verticalalignment='bottom', color='#222222'
        )

        self.fig.subplots_adjust(left=0.08, right=0.92, top=0.91, bottom=0.19, hspace=0.28)

    def update(self, frame):
        """Update plots with new data"""
        data = telemetry.get_arrays()
        latest = telemetry.get_latest()

        if latest is None or len(data['time']) < 2:
            return

        # Update attitude plot
        self.line_roll.set_data(data['time'], data['roll'])
        self.line_pitch.set_data(data['time'], data['pitch'])

        # Update altitude plot
        self.line_altitude.set_data(data['time'], data['altitude'])
        self.line_throttle.set_data(data['time'], [t * 100 for t in data['throttle']])

        # Update voltage plot
        self.line_voltage.set_data(data['time'], data['voltage'])

        # Auto-scale x-axis (last 30 seconds)
        if data['time'][-1] > HISTORY_TIME:
            xlim_min = data['time'][-1] - HISTORY_TIME
            xlim_max = data['time'][-1]
        else:
            xlim_min = 0
            xlim_max = HISTORY_TIME

        self.ax_voltage.set_xlim(xlim_min, xlim_max)

        # Auto-scale altitude y-axis
        if len(data['altitude']) > 0:
            alt_max = max(data['altitude']) if max(data['altitude']) > 5 else 5
            self.ax_altitude.set_ylim(-0.5, alt_max * 1.2)

        # Autoscale voltage axis over the visible window, always keeping the
        # safe-limit line and full-pack headroom in view
        visible = data['voltage'][data['time'] >= xlim_min]
        v_lo = min(visible.min(), MIN_SAFE_V)
        v_hi = max(visible.max(), MIN_SAFE_V, 25.4)
        pad = max(0.5, (v_hi - v_lo) * 0.1)
        self.ax_voltage.set_ylim(v_lo - pad, v_hi + pad)

        # Status info
        state_name = STATE_NAMES.get(latest['state'], 'UNKNOWN')
        if latest['voltage'] < NO_BATTERY_V:
            battery_str = f"NO BATTERY ({latest['voltage']:5.2f} V)"
        else:
            battery_pct = ((latest['voltage'] - MIN_SAFE_V) / (25.2 - MIN_SAFE_V)) * 100
            battery_pct = max(0, min(100, battery_pct))
            battery_str = f"{latest['voltage']:5.2f} V ({battery_pct:5.1f}%)"

        link_state, rate_hz = telemetry.link_health()
        low_battery = NO_BATTERY_V <= latest['voltage'] < MIN_SAFE_V

        self.badge_text.set_text(
            f'STATE: {state_name}  |  LINK: {rate_hz:4.1f} Hz {link_state}  '
            f'|  {telemetry.packet_count} pkts'
        )

        status = (
            f"ROLL {latest['roll']:+6.1f} deg   PITCH {latest['pitch']:+6.1f} deg   "
            f"ALT {latest['altitude']:5.2f} m   THROTTLE {latest['throttle'] * 100:5.1f}%\n"
            f"BATTERY {battery_str}   TIME {latest['time']:6.1f} s   "
            f"BAD FRAMES {telemetry.bad_frames}"
        )
        self.status_text.set_text(status)

        # Alert colours on the badge only: red (abort / lost / low battery),
        # yellow (stale), per-state colour otherwise.
        if latest['state'] == 6 or link_state == 'LOST' or low_battery:
            style = ('#fbdada', '#d1495b', '#7a1522')
        elif link_state == 'STALE':
            style = ('#fff3c4', '#e0b74a', '#6b4e00')
        else:
            style = self.STATE_STYLES.get(state_name, ('#e4e4e2', '#b5b5b0', '#333333'))

        if style != self._badge_style:
            self.badge_text.get_bbox_patch().set_facecolor(style[0])
            self.badge_text.get_bbox_patch().set_edgecolor(style[1])
            self.badge_text.set_color(style[2])
            self._badge_style = style

    def start(self):
        """Start animation"""
        self.anim = FuncAnimation(
            self.fig, self.update, interval=100, blit=False,
            cache_frame_data=False
        )
        plt.show()

# ==================== MAIN ====================

def main():
    if len(sys.argv) != 2:
        print(f"Usage: python {sys.argv[0]} <serial port>  (e.g. /dev/ttyACM1 or COM3)")
        sys.exit(2)
    serial_port = sys.argv[1]

    print("=== EDF HOPPER GROUND STATION ===")
    print(f"Connecting to {serial_port}...")

    # Auto-log this session to a timestamped CSV
    logger = SessionLogger()
    telemetry.logger = logger
    print(f"Logging to {logger.path}")
    
    # Start serial reader thread
    reader = threading.Thread(target=serial_reader_thread, args=(serial_port,), daemon=True)
    reader.start()
    
    # Wait for first packet
    print("Waiting for telemetry...")
    timeout = 10
    start = time.time()
    while len(telemetry.time) == 0:
        if time.time() - start > timeout:
            print("ERROR: No telemetry received!")
            print("Check:")
            print("  - Teensy USB connected (use the SECOND serial port, SerialUSB1)")
            print("  - Correct serial port")
            print("  - Flight computer powered on")
            sys.exit(1)
        time.sleep(0.1)
        
    print(f"Telemetry received! ({telemetry.packet_count} packets)")
    
    # Start real-time plotting
    print("Starting plots...")
    plotter = RealtimePlotter(serial_port)
    try:
        plotter.start()
    finally:
        logger.close()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nShutdown requested...")
        sys.exit(0)
