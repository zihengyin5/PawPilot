"""Screenshot capture + grounding aids (grid overlay, zoom crop).

Screenshots are kept in RAM only, never written to disk by default.

Grounding aids exist because small vision models (qwen2.5vl:7b) are bad at
estimating absolute 0-1000 coordinates from a bare screenshot — in real use
one kept clicking the wrong spot for the Notepad icon. Two cheap fixes:

- ``annotate_grid`` draws labelled grid lines every 100 normalized units
  (faint lines every 50), so the model can read coordinates off the image
  instead of guessing them.
- ``crop_around`` cuts a zoomed crop around a proposed click point with a
  crosshair at the exact point, so a second model call can verify/correct
  the location before anything is clicked.
"""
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


def _is_pil_image(image) -> bool:
    return hasattr(image, "size") and hasattr(image, "copy") and hasattr(image, "convert")


def annotate_grid(image, step: int = 100, minor_step: int = 50):
    """Return a copy of ``image`` with a labelled 0-1000 coordinate grid.

    Major lines + numeric labels every ``step`` units, faint lines every
    ``minor_step``. Non-PIL images (test fakes) are returned unchanged.
    """
    if not _is_pil_image(image):
        return image
    try:
        from PIL import ImageDraw, ImageFont
    except ImportError:  # pragma: no cover
        return image
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:  # older Pillow: fixed-size bitmap font
        font = ImageFont.load_default()
    img = image.convert("RGB").copy()
    w, h = img.size
    draw = ImageDraw.Draw(img)

    def px(v: int, total: int) -> int:
        return round(v / 1000 * (total - 1))

    for v in range(0, 1001, minor_step):
        major = v % step == 0
        color = (255, 0, 255) if major else (140, 60, 140)
        width = 2 if major else 1
        draw.line([(px(v, w), 0), (px(v, w), h - 1)], fill=color, width=width)
        draw.line([(0, px(v, h)), (w - 1, px(v, h))], fill=color, width=width)
    for v in range(0, 1001, step):
        label = str(v)
        # x label along the top, y label along the left; black chip behind
        # the text so it stays readable on any background.
        tx = min(max(px(v, w) + 2, 0), max(w - 48, 0))
        draw.rectangle([tx, 0, tx + 46, 22], fill=(0, 0, 0))
        draw.text((tx + 3, 2), label, fill=(255, 255, 0), font=font)
        ty = min(max(px(v, h) + 2, 0), max(h - 23, 0))
        draw.rectangle([0, ty, 46, ty + 22], fill=(0, 0, 0))
        draw.text((3, ty + 2), label, fill=(0, 255, 255), font=font)
    return img


def crop_around(image, x: int, y: int, radius: int = 140, scale: int = 3):
    """Zoomed crop around normalized point (x, y) with a crosshair on it.

    Returns ``(crop_image, (left, top, right, bottom))`` where the box is in
    normalized 0-1000 coordinates. The crosshair marks exactly where the
    proposed click would land, so a verifier model can judge/correct it.
    """
    if not _is_pil_image(image):
        raise ValueError("crop_around needs a PIL image")
    from PIL import ImageDraw

    w, h = image.size
    left_n, right_n = max(0, x - radius), min(1000, x + radius)
    top_n, bottom_n = max(0, y - radius), min(1000, y + radius)
    box_px = (round(left_n / 1000 * w), round(top_n / 1000 * h),
              round(right_n / 1000 * w), round(bottom_n / 1000 * h))
    crop = image.convert("RGB").crop(box_px)
    # Upscale so small icons are actually visible to the model (cap width).
    target_w = min(crop.size[0] * scale, 1024)
    if crop.size[0] and target_w != crop.size[0]:
        target_h = max(1, round(crop.size[1] * target_w / crop.size[0]))
        crop = crop.resize((target_w, target_h))
    cw, ch = crop.size
    # Crosshair at the proposed point, mapped into crop pixels.
    cx = round((x - left_n) / max(right_n - left_n, 1) * (cw - 1))
    cy = round((y - top_n) / max(bottom_n - top_n, 1) * (ch - 1))
    draw = ImageDraw.Draw(crop)
    arm = max(12, cw // 24)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        draw.line([(cx + dx * 4, cy + dy * 4), (cx + dx * arm, cy + dy * arm)],
                  fill=(255, 0, 0), width=3)
    draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], outline=(255, 0, 0), width=3)
    draw.rectangle([0, 0, cw - 1, ch - 1], outline=(255, 0, 255), width=3)
    return crop, (left_n, top_n, right_n, bottom_n)


def fingerprint(image) -> bytes | None:
    """Tiny grayscale thumbnail bytes for before/after change detection."""
    if not _is_pil_image(image):
        return None
    try:
        return image.convert("L").resize((48, 27)).tobytes()
    except Exception:  # pragma: no cover - defensive
        return None


def change_ratio(before: bytes | None, after: bytes | None) -> float | None:
    """Fraction of thumbnail pixels that changed noticeably (0..1)."""
    if not before or not after or len(before) != len(after):
        return None
    changed = sum(1 for a, b in zip(before, after) if abs(a - b) > 16)
    return changed / len(before)


def capture(max_width: int = 1600) -> Screenshot:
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
