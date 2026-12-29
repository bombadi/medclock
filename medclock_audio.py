"""Non-blocking USB playback of bundled, individually selectable chimes."""

from array import array
from pathlib import Path
import subprocess
import sys
import time
import wave

from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME, sound_path, validate_volume


def render_scaled(source, target, volume):
    """Scale PCM16 samples in software; never mute a reminder completely."""
    validate_volume(volume)
    with wave.open(str(source), "rb") as r:
        params = r.getparams()
        if params.sampwidth != 2 or params.comptype != "NONE":
            raise ValueError("Alarmton muss unkomprimiertes PCM16 sein.")
        samples = array("h")
        samples.frombytes(r.readframes(params.nframes))
    if sys.byteorder != "little":
        samples.byteswap()
    gain = volume / 100.0
    for i, sample in enumerate(samples):
        samples[i] = round(sample * gain)
    if sys.byteorder != "little":
        samples.byteswap()
    temporary = Path(target).with_suffix(".tmp.wav")
    with wave.open(str(temporary), "wb") as out:
        out.setparams(params)
        out.writeframes(samples.tobytes())
    temporary.replace(target)


def make_tone(path):
    """Create a volume-scaled copy of the default bundled tone."""
    render_scaled(sound_path(DEFAULT_TONE), path, DEFAULT_VOLUME)


class AlarmAudio:
    def __init__(self, directory, device="plughw:CARD=Device,DEV=0"):
        self.path = Path(directory) / "alarm-tone.wav"
        self.device = device
        self.process = None
        self.key = None
        self.settings = None
        self.rendered_settings = None
        self.failed = False
        self.next_time = 0
        self.started_at = 0

    def poll(self, key, tone=DEFAULT_TONE, volume=DEFAULT_VOLUME):
        requested = (tone, volume)
        if key != self.key or requested != self.settings:
            self.stop()
            self.key = key
            self.settings = requested
            self.failed = False
            self.next_time = 0
        if key is None:
            return
        if self.process is not None and self.process.poll() is not None:
            self.failed = self.process.returncode != 0
            if self.failed:
                print("WARNING: ALSA alarm audio failed.", flush=True)
            self.process = None
        if self.process is not None and time.monotonic() - self.started_at > 5:
            # A stuck aplay must not prevent the next alarm pulse.
            self.stop_process()
            self.failed = True
            print("WARNING: ALSA alarm playback timed out.", flush=True)
        if self.process is None and time.monotonic() >= self.next_time:
            self.next_time = time.monotonic() + 6
            try:
                if self.rendered_settings != requested or not self.path.exists():
                    render_scaled(sound_path(tone), self.path, volume)
                    self.rendered_settings = requested
                self.started_at = time.monotonic()
                self.process = subprocess.Popen(
                    ["aplay", "-q", "-D", self.device, str(self.path)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except (OSError, ValueError, wave.Error) as exc:
                self.failed = True
                print(f"WARNING: Cannot start alarm audio: {exc}", flush=True)

    def stop_process(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None

    def stop(self):
        self.stop_process()
        self.key = None
