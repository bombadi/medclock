"""Non-blocking USB audio alarm (original simple electronic beep)."""

import math
from pathlib import Path
import struct
import subprocess
import time
import wave


def make_tone(path):
    """Two short 660-Hz pulses, with gentle attack/release; no music asset."""
    rate = 48000
    samples = bytearray()
    for i in range(int(rate * 1.15)):
        t = i / rate
        pulse = t if t < 0.4 else t - 0.7 if 0.7 <= t < 1.1 else -1
        envelope = min(1.0, pulse / 0.025, (0.4 - pulse) / 0.025) if pulse >= 0 else 0
        v = int(32767 * 0.22 * max(0, envelope) * math.sin(2 * math.pi * 660 * t))
        samples.extend(struct.pack("<hh", v, v))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples)


class AlarmAudio:
    def __init__(self, directory, device="plughw:CARD=Device,DEV=0"):
        self.path = Path(directory) / "alarm-tone.wav"
        self.device = device
        self.process = None
        self.key = None
        self.failed = False
        self.next_time = 0
        make_tone(self.path)

    def poll(self, key):
        if key != self.key:
            self.stop()
            self.key = key
            self.failed = False
            self.next_time = 0
        if key is None:
            return
        if self.process is not None and self.process.poll() is not None:
            self.failed = self.process.returncode != 0
            if self.failed:
                print("WARNING: ALSA alarm audio failed.", flush=True)
            self.process = None
        if self.process is None and time.monotonic() >= self.next_time:
            self.next_time = time.monotonic() + 6
            try:
                self.process = subprocess.Popen(
                    ["aplay", "-q", "-D", self.device, str(self.path)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                self.failed = True
                print(f"WARNING: Cannot start alarm audio: {exc}", flush=True)

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
        self.key = None
