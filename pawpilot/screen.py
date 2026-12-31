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

from .i18n import t


@dataclass
class Screenshot:
    image: object  # PIL.Image, possibly downscaled for the model
    screen_w: int  # real screen pixels (for coordinate conversion)
    screen_h: int
    original: object | None = None  # native resolution, in memory only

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
        font = ImageFont.load_default(size=max(10, min(16, image.width // 65)))
    except TypeError:  # older Pillow: fixed-size bitmap font
        font = ImageFont.load_default()
    img = image.convert("RGB").copy()
    w, h = img.size
    draw = ImageDraw.Draw(img, "RGBA")

    def px(v: int, total: int) -> int:
        return round(v / 1000 * (total - 1))

    for v in range(0, 1001, minor_step):
        major = v % step == 0
        color = (255, 0, 255) if major else (160, 60, 160, 78)
        width = 1
        draw.line([(px(v, w), 0), (px(v, w), h - 1)], fill=color, width=width)
        draw.line([(0, px(v, h)), (w - 1, px(v, h))], fill=color, width=width)
    for v in range(0, 1001, step):
        label = str(v)
        # x label along the top, y label along the left; black chip behind
        # the text so it stays readable on any background.
        tw = round(draw.textlength(label, font=font)) + 6
        tx = min(px(v, w) + 2, max(w - tw, 0))
        draw.rectangle([tx, 0, tx + tw, 20], fill=(0, 0, 0, 155))
        draw.text((tx + 3, 2), label, fill=(255, 255, 0), font=font)
        if v == 0:
            continue
        ty = min(max(px(v, h) + 2, 0), max(h - 23, 0))
        draw.rectangle([0, ty, tw, ty + 20], fill=(0, 0, 0, 155))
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
    from PIL import ImageDraw, ImageFont

    w, h = image.size
    left_n, right_n = max(0, x - radius), min(1000, x + radius)
    top_n, bottom_n = max(0, y - radius), min(1000, y + radius)
    def pixel(value, length):
        return round(value / 1000 * (length - 1))

    left, top = pixel(left_n, w), pixel(top_n, h)
    box_px = (left, top, pixel(right_n, w) + 1, pixel(bottom_n, h) + 1)
    crop = image.crop(box_px).convert("RGB")
    sw, sh = crop.size
    # Upscale so small icons are actually visible to the model (cap width).
    target_w = min(crop.size[0] * scale, 1024)
    if crop.size[0] and target_w != crop.size[0]:
        target_h = max(1, round(crop.size[1] * target_w / crop.size[0]))
        crop = crop.resize((target_w, target_h))
    cw, ch = crop.size
    # Crosshair at the proposed point, mapped into crop pixels.
    # Pillow resizes pixel centers, including in asymmetric edge crops.
    cx = round((pixel(x, w) - left + .5) * cw / sw - .5)
    cy = round((pixel(y, h) - top + .5) * ch / sh - .5)
    # Absolute normalized coordinates, even for clipped crops at screen edges.
    # Leave a clear patch under the crosshair and avoid labels on tiny crops.
    if cw >= 120 and ch >= 90:
        clear = crop.crop((cx - 7, cy - 7, cx + 8, cy + 8))
        grid = ImageDraw.Draw(crop, "RGBA")
        try:
            font = ImageFont.load_default(size=14)
        except TypeError:
            font = ImageFont.load_default()
        for horizontal, lo, hi, length, origin, span, pixels in (
                (False, left_n, right_n, w, left, sw, cw),
                (True, top_n, bottom_n, h, top, sh, ch)):
            last_label = -50
            for v in range((lo // 20 + 1) * 20, hi, 20):
                pos = round((pixel(v, length) - origin + .5) * pixels / span - .5)
                line = (0, pos, cw - 1, pos) if horizontal else (pos, 0, pos, ch - 1)
                grid.line(line, fill=(255, 0, 255, 85))
                if pos - last_label < (17 if horizontal else 30) or pos < 16:
                    continue
                last_label = pos
                tx, ty = (1, min(pos, ch - 15)) if horizontal else (min(pos, cw - 28), 1)
                grid.rectangle((tx, ty, tx + 26, ty + 15), fill=(0, 0, 0, 170))
                grid.text((tx + 1, ty), str(v), fill="cyan" if horizontal else "yellow", font=font)
        crop.paste(clear, (cx - 7, cy - 7))
    draw = ImageDraw.Draw(crop)
    arm = max(12, cw // 24)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        draw.line([(cx + dx * 4, cy + dy * 4), (cx + dx * arm, cy + dy * arm)],
                  fill=(255, 0, 0), width=3)
    draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], outline=(255, 0, 0), width=3)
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


def capture(max_width: int = 1600, lang="en") -> Screenshot:
    """Grab the primary screen. Lazy PIL import keeps headless tests working."""
    try:
        from PIL import ImageGrab
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("Pillow — pip install -r requirements.txt") from e
    try:
        full = ImageGrab.grab()
    except Exception as e:  # headless / no display / Wayland restrictions
        raise RuntimeError(f"{t('desktop', lang)} ({e})") from e
    full = full.convert("RGB") if full.mode != "RGB" else full
    w, h = full.size
    return Screenshot(image=downscale(full, max_width),
                      screen_w=w, screen_h=h, original=full)


def local_fingerprint(shot, x, y):
    """Sample the target region so a tiny toggle is visible in the outcome."""
    image = shot.original or shot.image
    if not _is_pil_image(image):
        return None
    w, h = image.size
    cx, cy = round(x / 1000 * (w - 1)), round(y / 1000 * (h - 1))
    region = image.crop((cx - 32, cy - 32, cx + 32, cy + 32))
    return region.convert("RGB").resize((32, 32)).tobytes()
