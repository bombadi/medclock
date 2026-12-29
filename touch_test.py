#!/usr/bin/env python3
"""MedClock touch smoke test for the capacitive PiTFT.

Shows hit targets and reports raw/rotated coordinates using Linux evdev.
No desktop or SDL video device is required.
"""

import argparse
import os
import select

from display_test import (
    HEIGHT, WIDTH, MASKS, framebuffer_stride, frame_bytes, write_frame, pygame,
)
from evdev import InputDevice, ecodes, list_devices


def scale_axis(value, low, high, size):
    if high <= low:
        raise ValueError(f"Invalid axis range: {low}..{high}")
    return round(max(0.0, min(1.0, (value - low) / (high - low))) * (size - 1))


def map_touch(raw_x, raw_y, x_min, x_max, y_min, y_max):
    """Map portrait touch coordinates to the observed landscape orientation."""
    screen_x = WIDTH - 1 - scale_axis(raw_y, y_min, y_max, WIDTH)
    screen_y = scale_axis(raw_x, x_min, x_max, HEIGHT)
    return screen_x, screen_y


def find_touch_device(path=None):
    if path:
        return InputDevice(path)
    for candidate in list_devices():
        try:
            device = InputDevice(candidate)
        except OSError:
            continue
        if "EP0110M09" in device.name:
            return device
        device.close()
    raise RuntimeError("PiTFT EP0110M09 not found; specify --input /dev/input/eventN")


def render(fonts, buttons, visited, raw, point, last, pressed):
    surface = pygame.Surface((WIDTH, HEIGHT), 0, 16, MASKS)
    surface.fill((13, 22, 33))
    small, medium, large = fonts

    def label(text, center, font, color=(239, 246, 255)):
        image = font.render(text, True, color)
        surface.blit(image, image.get_rect(center=center))

    label("MedClock", (160, 22), medium)
    label("Touch-Test", (160, 48), small, (165, 185, 205))

    for name, rect in buttons.items():
        color = (34, 139, 93) if name in visited else (39, 71, 102)
        pygame.draw.rect(surface, color, rect, border_radius=8)
        if name == last:
            pygame.draw.rect(surface, (126, 225, 176), rect, 2, border_radius=8)
        label(name, rect.center, medium if name != "MITTE" else large)

    if raw is not None:
        label(f"Roh: {raw[0]}, {raw[1]}", (160, 159), small)
        label(f"Pixel: {point[0]}, {point[1]}", (160, 179), small)
        cx, cy = point
        color = (255, 206, 79) if pressed else (160, 192, 215)
        pygame.draw.circle(surface, color, point, 10, width=2)
        pygame.draw.line(surface, color, (cx - 14, cy), (cx + 14, cy), 1)
        pygame.draw.line(surface, color, (cx, cy - 14), (cx, cy + 14), 1)
    else:
        label("Tippe auf alle 5 Felder", (160, 159), small)

    footer = "ALLE 5 OK" if len(visited) == len(buttons) else f"{len(visited)}/{len(buttons)} erkannt"
    label(footer, (160, 215), small, (126, 225, 176))
    return surface


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/fb1", help="Framebuffer device")
    parser.add_argument("--input", help="Touch event device (automatically detected by default)")
    args = parser.parse_args()

    touch = find_touch_device(args.input)
    fd = None
    pygame.font.init()
    try:
        # The observed driver provides legacy absolute coordinates as well as
        # multi-touch events. Use ABS_X/Y only, so events are not duplicated.
        ax = touch.absinfo(ecodes.ABS_X)
        ay = touch.absinfo(ecodes.ABS_Y)
        if ax is None or ay is None:
            raise RuntimeError("Touch device does not provide ABS_X / ABS_Y")
        print(f"Touch: {touch.name} ({touch.path})")
        print(f"Raw ranges: X={ax.min}..{ax.max}, Y={ay.min}..{ay.max}")
        print("Tap all five targets. Ctrl+C to stop.")

        stride = framebuffer_stride(args.device)
        fd = os.open(args.device, os.O_WRONLY)
        fonts = tuple(pygame.font.Font(None, size) for size in (20, 27, 34))
        buttons = {
            "OL": pygame.Rect(8, 8, 68, 45),
            "OR": pygame.Rect(244, 8, 68, 45),
            "UL": pygame.Rect(8, 187, 68, 45),
            "UR": pygame.Rect(244, 187, 68, 45),
            "MITTE": pygame.Rect(90, 74, 140, 65),
        }
        visited = set()
        x, y = ax.value, ay.value
        down = False
        was_down = False
        raw = point = last = None

        def refresh():
            surface = render(fonts, buttons, visited, raw, point, last, down)
            write_frame(fd, frame_bytes(surface, stride))

        refresh()
        while True:
            readable, _, _ = select.select([touch.fd], [], [], 0.15)
            if not readable:
                continue
            dirty = False
            try:
                for event in touch.read():
                    if event.type == ecodes.EV_ABS:
                        if event.code == ecodes.ABS_X:
                            x = event.value
                        elif event.code == ecodes.ABS_Y:
                            y = event.value
                    elif event.type == ecodes.EV_KEY and event.code == ecodes.BTN_TOUCH:
                        down = bool(event.value)
                    elif event.type == ecodes.EV_SYN and event.code == ecodes.SYN_REPORT:
                        # Read both coordinates only after the full kernel
                        # report, retaining an axis value if it did not change.
                        if down or was_down:
                            raw = x, y
                            point = map_touch(x, y, ax.min, ax.max, ay.min, ay.max)
                            dirty = True
                        if down and not was_down:
                            last = next((name for name, rect in buttons.items()
                                         if rect.collidepoint(point)), None)
                            if last is not None:
                                visited.add(last)
                            print(f"raw={raw} -> screen={point} -> {last or 'no target'}", flush=True)
                        was_down = down
            except BlockingIOError:
                pass
            if dirty:
                refresh()
    except KeyboardInterrupt:
        print("\nTouch test finished.")
    finally:
        if fd is not None:
            os.close(fd)
        touch.close()
        pygame.font.quit()


if __name__ == "__main__":
    main()
