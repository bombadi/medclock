#!/usr/bin/env python3
"""Generate the ten original short electronic notification sounds.

These are original synthesized sound effects, not songs or samples from
existing recordings. Run this script to reproduce the bundled WAV files.
"""

import math
from pathlib import Path
import struct
import wave

from medclock_tones import TONE_OPTIONS

RATE = 24000
# Each voice: start, duration, initial/final frequency, modal partials
# (frequency multiplier and relative amplitude), decay, relative gain.
BELL = ((1, .78), (2.02, .18), (2.74, .07))
WARM = ((1, .85), (2, .12), (3, .035))
WOOD = ((1, .80), (2.76, .13), (4.15, .025))
BOWL = ((1, .83), (1.52, .12), (2.36, .065))
GLASS = ((1, .77), (2.18, .14), (3.07, .04))

SPECS = (
    ((0, 1.35, 485, 485, BOWL, 2.3, 1),),
    ((0, .63, 766, 766, BELL, 3.1, 1), (.45, .78, 890, 890, BELL, 3.5, .73)),
    ((0, .47, 535, 535, WARM, 1.9, 1), (.65, .47, 535, 535, WARM, 1.9, .85)),
    ((0, .52, 420, 420, WOOD, 3.2, 1), (.50, .72, 610, 610, WOOD, 3.5, .85)),
    ((0, 1.55, 345, 345, BOWL, 1.8, 1),),
    ((0, .88, 465, 575, WARM, 1.3, 1), (.76, .48, 575, 575, BELL, 3.1, .61)),
    ((0, .64, 890, 685, GLASS, 3.4, 1), (.58, .56, 765, 590, GLASS, 3.7, .72)),
    ((0, .83, 628, 628, BELL, 2.7, 1), (.62, .79, 510, 510, BELL, 2.9, .78)),
    ((0, 1.42, 375, 392, ((1,.7),(2,.15),(3,.06)), 1.8, 1),),
    ((0, .40, 520, 520, WARM, 1.4, 1), (.49, .40, 610, 610, WARM, 1.4, .83), (.98, .48, 520, 520, WARM, 1.7, .72)),
)


def render(voices, target):
    duration = max(start + length for start, length, *_ in voices) + .12
    samples = [0.0] * math.ceil(duration * RATE)
    for start, length, f0, f1, partials, decay, gain in voices:
        for j in range(int(length * RATE)):
            t = j / RATE
            envelope = min(1.0, t / .035, (length - t) / .09)
            phase = 2*math.pi*(f0*t + .5*(f1-f0)*t*t/length)
            signal = sum(amp*math.sin(phase*ratio) * math.exp(-decay*t*(1+.25*(ratio-1)))
                         for ratio, amp in partials)
            samples[int(start*RATE)+j] += gain * max(0.0, envelope) * signal
    peak = max(abs(v) for v in samples)
    pcm = bytearray()
    for sample in samples:
        value = int(sample / peak * .72 * 32767)
        pcm.extend(struct.pack("<hh", value, value))
    with wave.open(str(target), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)


def render_volume_feedback(target):
    """A single gentle UI beep, no lead-in silence or slow fade."""
    duration, attack, release = .21, .006, .065
    pcm = bytearray()
    frames = round(duration * RATE)
    for i in range(frames):
        t = i / RATE
        edge = min(1.0, t / attack, (frames - 1 - i) / RATE / release)
        envelope = .5 - .5 * math.cos(math.pi * max(0.0, edge))
        phase = 2 * math.pi * 640 * t
        signal = (.93 * math.sin(phase) + .07 * math.sin(2 * phase))
        value = round(32767 * .60 * envelope * signal)
        pcm.extend(struct.pack("<hh", value, value))
    with wave.open(str(target), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)


def generate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for (tone, _label), voices in zip(TONE_OPTIONS, SPECS):
        render(voices, directory / (tone + ".wav"))
    render_volume_feedback(directory / "volume-feedback.wav")


if __name__ == "__main__":
    generate(Path(__file__).resolve().parent / "sounds")
