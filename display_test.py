#!/usr/bin/env python3
"""MedClock hardware smoke test: Pygame -> RGB565 -> Linux framebuffer.

No desktop, X11, Wayland or SDL video device is required.
Run on the Pi: sudo /usr/bin/python3 display_test.py
"""

import argparse
from datetime import datetime
import os
from pathlib import Path
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

WIDTH, HEIGHT = 320, 240
MASKS = (0xF800, 0x07E0, 0x001F, 0)
ROW_BYTES = WIDTH * 2


def draw_frame(fonts):
    """Render directly to a native-endian RGB565 software surface."""
    surface = pygame.Surface((WIDTH, HEIGHT), 0, 16, MASKS)
    surface.fill((13, 22, 33))

    def label(text, x, y, font, color=(239, 246, 255)):
        rendered = font.render(text, True, color)
        surface.blit(rendered, rendered.get_rect(center=(x, y)))

    small, medium, large = fonts
    label("MedClock", 160, 25, medium)
    label(datetime.now().strftime("%H:%M:%S"), 160, 77, large)
    label("Display-Test | 320 x 240", 160, 114, small, (171, 188, 208))
    pygame.draw.line(surface, (48, 66, 86), (16, 132), (303, 132))

    # The labels help detect swapped red/blue channels or bad byte order.
    for x, (color, name) in zip(
        (16, 114, 212),
        (((255, 0, 0), "ROT"), ((0, 255, 0), "GRUEN"), ((0, 0, 255), "BLAU")),
    ):
        pygame.draw.rect(surface, color, (x, 144, 92, 36), border_radius=5)
        label(name, x + 46, 195, small)

    label("RGB565  /  framebuffer", 160, 221, small, (171, 188, 208))

    # Orientation markers: green top-left, yellow top-right,
    # cyan bottom-left, magenta bottom-right.
    for rect, color in (
        ((0, 0, 8, 8), (0, 255, 0)),
        ((312, 0, 8, 8), (255, 255, 0)),
        ((0, 232, 8, 8), (0, 255, 255)),
        ((312, 232, 8, 8), (255, 0, 255)),
    ):
        pygame.draw.rect(surface, color, rect)
    return surface


def framebuffer_stride(device):
    """Verify the expected geometry before writing to the framebuffer."""
    sysfs = Path("/sys/class/graphics") / Path(device).name
    geometry = tuple(map(int, (sysfs / "virtual_size").read_text().strip().split(",")))
    depth = int((sysfs / "bits_per_pixel").read_text().strip())
    if geometry != (WIDTH, HEIGHT) or depth != 16:
        raise RuntimeError(f"Unexpected framebuffer: {geometry}, {depth} bpp")
    stride_path = sysfs / "stride"
    stride = int(stride_path.read_text().strip()) if stride_path.exists() else ROW_BYTES
    if stride < ROW_BYTES:
        raise RuntimeError(f"Invalid framebuffer stride: {stride}")
    return stride


def frame_bytes(surface, stride):
    pitch = surface.get_pitch()
    if surface.get_masks() != MASKS or surface.get_bytesize() != 2:
        raise RuntimeError(f"Unexpected Pygame format: {surface.get_masks()}")
    # Pygame's RGB565 software surface uses native byte order (little-endian
    # on the Pi Zero). Respect both software-surface and framebuffer pitch.
    raw = surface.get_buffer().raw
    if pitch == stride == ROW_BYTES:
        return raw
    padding = bytes(stride - ROW_BYTES)
    return b"".join(
        raw[y * pitch : y * pitch + ROW_BYTES] + padding for y in range(HEIGHT)
    )


def write_frame(fd, data):
    os.lseek(fd, 0, os.SEEK_SET)
    remaining = memoryview(data)
    while remaining:
        count = os.write(fd, remaining)
        if count <= 0:
            raise OSError("Framebuffer write returned no bytes")
        remaining = remaining[count:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/fb1")
    parser.add_argument("--seconds", type=int, default=30, help="0 = until Ctrl+C")
    parser.add_argument("--png", type=Path, help="Save a preview PNG instead of using hardware")
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds must be zero or positive")

    # Only initialize fonts; draw on a software surface, not a video window.
    pygame.font.init()
    try:
        fonts = tuple(pygame.font.Font(None, size) for size in (22, 32, 64))
        if args.png:
            pygame.image.save(draw_frame(fonts), str(args.png))
            print(f"Preview saved to {args.png}")
            return

        stride = framebuffer_stride(args.device)
        fd = os.open(args.device, os.O_WRONLY)
        try:
            print(f"Writing {WIDTH}x{HEIGHT} RGB565 to {args.device} (stride {stride})")
            print("Check the clock, colour bars and corner markers. Ctrl+C to stop.")
            start = time.monotonic()
            while True:
                write_frame(fd, frame_bytes(draw_frame(fonts), stride))
                if args.seconds and time.monotonic() - start >= args.seconds:
                    break
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            os.close(fd)
        print("Display test finished.")
    finally:
        pygame.font.quit()


if __name__ == "__main__":
    main()
