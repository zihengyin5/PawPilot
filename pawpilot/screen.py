"""Screenshot capture — kept in RAM only, never written to disk by default."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Screenshot:
    image: object  # PIL.Image, possibly downscaled for the model
    screen_w: int  # real screen pixels (for coordinate conversion)
    screen_h: int

    @property
    def size(self) -> tuple[int, int]:
        return self.screen_w, self.screen_h


def downscale(image, max_width: int):
    """Shrink a PIL image to at most max_width, preserving aspect ratio."""
    w, h = image.size
    if w <= max_width:
        return image
    new_h = max(1, round(h * max_width / w))
    return image.resize((max_width, new_h))


def capture(max_width: int = 1280) -> Screenshot:
    """Grab the primary screen. Lazy PIL import keeps headless tests working."""
    try:
        from PIL import ImageGrab
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("Pillow is required: pip install -r requirements.txt") from e
    try:
        full = ImageGrab.grab()
    except Exception as e:  # headless / no display / Wayland restrictions
        raise RuntimeError(
            f"Could not capture the screen ({e}). PawPilot needs a real desktop "
            "session (Windows/macOS/X11); it cannot run headless."
        ) from e
    w, h = full.size
    return Screenshot(image=downscale(full.convert("RGB"), max_width),
                      screen_w=w, screen_h=h)
