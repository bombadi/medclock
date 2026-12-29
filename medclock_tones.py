"""Bundled original, non-musical MedClock alarm sounds."""

from pathlib import Path

TONE_OPTIONS = (
    ("01-sanfter-gong", "Sanfter Gong"),
    ("02-kristall", "Kristallglocke"),
    ("03-warme-impulse", "Warme Doppelimpulse"),
    ("04-holzglocke", "Holzglocke"),
    ("05-klangschale", "Klangschale"),
    ("06-morgenruf", "Sanfter Morgenruf"),
    ("07-glastropfen", "Glastropfen"),
    ("08-ruhige-glocken", "Ruhige Glocken"),
    ("09-luftklang", "Luftklang"),
    ("10-dreifachruf", "Sanfter Dreifachruf"),
)
TONE_IDS = {key for key, _ in TONE_OPTIONS}
DEFAULT_TONE = TONE_OPTIONS[0][0]
DEFAULT_VOLUME = 35
MIN_VOLUME = 10
MAX_VOLUME = 100
VOLUME_STEP = 10


def sound_path(tone):
    if tone not in TONE_IDS:
        raise ValueError("Unbekannter Alarmton.")
    return Path(__file__).resolve().parent / "sounds" / (tone + ".wav")


def volume_feedback_path():
    # A UI sound effect, not one of the ten selectable reminder tones.
    return Path(__file__).resolve().parent / "sounds" / "volume-feedback.wav"


def validate_volume(value):
    if not isinstance(value, int) or not MIN_VOLUME <= value <= MAX_VOLUME:
        raise ValueError(f"Lautstärke muss zwischen {MIN_VOLUME} und {MAX_VOLUME}% liegen.")
    return value
