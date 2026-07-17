#!/usr/bin/env python3
"""
Carousel compositor for thechrishein.com personal brand slides.
Usage: python3 generate.py <carousel.json> [--out <output_dir>]
"""

import argparse
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter

# Canvas
W, H = 1080, 1350

# Palette
COLOR_TEXT   = "#F5F5F5"
COLOR_MUTED  = "#AAAAAA"
COLOR_ACCENT = "#C9A84C"   # warm gold placeholder
COLOR_SCRIM  = (10, 10, 10)

# Font paths (Liberation Sans placeholder — swap via env vars when real font available)
FONT_DIR     = Path("/usr/share/fonts/truetype/liberation")
FONT_REGULAR = os.environ.get("CAROUSEL_FONT_REGULAR", str(FONT_DIR / "LiberationSans-Regular.ttf"))
FONT_BOLD    = os.environ.get("CAROUSEL_FONT_BOLD",    str(FONT_DIR / "LiberationSans-Bold.ttf"))

# Style presets — sizes tuned to match reference (@jjaydenlay style):
# text sits naturally in image, smaller scale, no heavy overlay
STYLE_PRESETS = {
    "hook": {
        "font_path":    FONT_BOLD,
        "font_size":    72,
        "line_spacing": 1.15,
        "margin_x":     72,
        "valign":       "bottom",
        "uppercase":    False,
        "subtext_size": 36,
        "subtext_gap":  20,
    },
    "framework": {
        "font_path":    FONT_REGULAR,
        "font_size":    46,
        "line_spacing": 1.4,
        "margin_x":     72,
        "valign":       "bottom",
        "uppercase":    False,
        "subtext_size": 32,
        "subtext_gap":  16,
    },
    "reflective": {
        "font_path":    FONT_REGULAR,
        "font_size":    40,
        "line_spacing": 1.5,
        "margin_x":     80,
        "valign":       "bottom",
        "uppercase":    False,
        "subtext_size": 28,
        "subtext_gap":  16,
    },
}

VALID_STYLES = set(STYLE_PRESETS.keys())


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        print(f"[warn] Font not found: {path}", file=sys.stderr)
        return ImageFont.load_default()


def fit_image(img: Image.Image, w: int, h: int) -> Image.Image:
    """Cover-fit: scale to fill canvas, centre-crop."""
    ratio_img    = img.width / img.height
    ratio_canvas = w / h
    if ratio_img > ratio_canvas:
        new_h = h
        new_w = int(ratio_img * h)
    else:
        new_w = w
        new_h = int(w / ratio_img)
    img  = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - w) // 2
    top  = (new_h - h) // 2
    return img.crop((left, top, left + w, top + h))


def apply_scrim(canvas: Image.Image, opacity: float, direction: str) -> Image.Image:
    """
    Minimal scrim — only adds darkness where actually needed.
    direction: 'none' | 'full' | 'bottom' | 'top' | 'left'
    """
    if direction == "none" or opacity <= 0:
        return canvas
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(layer)
    alpha = int(opacity * 255)

    if direction == "full":
        draw.rectangle([0, 0, W, H], fill=(*COLOR_SCRIM, alpha))
    elif direction == "bottom":
        # Gradient fades in over the bottom 55% of the image
        fade_start = int(H * 0.45)
        for y in range(H):
            if y < fade_start:
                continue
            t = (y - fade_start) / (H - fade_start)
            draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, int(t * alpha)))
    elif direction == "top":
        fade_end = int(H * 0.55)
        for y in range(fade_end):
            t = 1.0 - y / fade_end
            draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, int(t * alpha)))
    elif direction == "left":
        fade_end = int(W * 0.65)
        for x in range(fade_end):
            t = 1.0 - x / fade_end
            draw.line([(x, 0), (x, H)], fill=(*COLOR_SCRIM, int(t * alpha)))

    return Image.alpha_composite(canvas.convert("RGBA"), layer)


def text_shadow(canvas: Image.Image, text_y: int, block_h: int,
                margin_x: int, padding: int = 40) -> Image.Image:
    """
    Paint a very subtle localized shadow band behind the text block only.
    Used instead of a full-frame scrim so the image reads through.
    """
    y0 = max(0, text_y - padding)
    y1 = min(H, text_y + block_h + padding)
    band_h = y1 - y0
    if band_h <= 0:
        return canvas

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(layer)
    # Solid centre, feathered top and bottom
    feather = min(padding, band_h // 3)
    for y in range(y0, y1):
        t_top    = min(1.0, (y - y0) / max(feather, 1))
        t_bottom = min(1.0, (y1 - y) / max(feather, 1))
        t = min(t_top, t_bottom)
        a = int(t * 140)  # max alpha ~55% at centre
        draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, a))

    result = Image.alpha_composite(canvas.convert("RGBA"), layer)
    # Blur the shadow band for a soft look
    blurred = result.filter(ImageFilter.GaussianBlur(radius=30))
    # Composite: keep sharp image everywhere except the shadow band
    mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(mask).rectangle([0, y0, W, y1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=40))
    out = canvas.convert("RGBA")
    out.paste(blurred, mask=mask)
    return out


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words, lines, current = text.split(), [], ""
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    for word in words:
        candidate = (current + " " + word).strip()
        if dummy.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def measure_block(lines: list[str], font: ImageFont.FreeTypeFont,
                  line_spacing: float) -> tuple[int, int]:
    dummy  = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    max_w  = 0
    total_h = 0
    lh = font.size
    for i, line in enumerate(lines):
        max_w = max(max_w, dummy.textbbox((0, 0), line, font=font)[2])
        total_h += int(lh * line_spacing) if i < len(lines) - 1 else lh
    return max_w, total_h


def draw_text_block(draw: ImageDraw.Draw, lines: list[str], font: ImageFont.FreeTypeFont,
                    x: int, y: int, color: str, line_spacing: float,
                    accent_words: list[str] | None = None) -> int:
    lh = font.size
    cy = y
    for line in lines:
        if accent_words:
            _draw_accented_line(draw, line, font, x, cy, color, accent_words)
        else:
            draw.text((x, cy), line, font=font, fill=color)
        cy += int(lh * line_spacing)
    return cy


def _draw_accented_line(draw: ImageDraw.Draw, line: str, font: ImageFont.FreeTypeFont,
                        x: int, y: int, color: str, accent_words: list[str]):
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    cx = x
    for word in line.split(" "):
        fill = COLOR_ACCENT if word.strip(".,!?:;\"'") in accent_words else color
        draw.text((cx, y), word, font=font, fill=fill)
        cx += dummy.textbbox((0, 0), word + " ", font=font)[2]


def compute_text_y(block_h: int, valign: str, margin_top: int | None,
                   zone_top: int, zone_bottom: int) -> int:
    if margin_top is not None:
        return margin_top
    area_h = zone_bottom - zone_top
    if valign == "center":
        return zone_top + (area_h - block_h) // 2
    elif valign == "top":
        return zone_top + 72
    elif valign == "bottom":
        return zone_bottom - block_h - 100
    return zone_top + (area_h - block_h) // 2


def composite_slide(slide: dict, images_dir: Path, out_path: Path):
    style_key = slide.get("style", "framework")
    if style_key not in VALID_STYLES:
        style_key = "framework"

    preset = dict(STYLE_PRESETS[style_key])
    if "font_size"  in slide: preset["font_size"]  = slide["font_size"]
    if "valign"     in slide: preset["valign"]      = slide["valign"]
    if "margin_top" in slide: preset["margin_top"]  = slide["margin_top"]
    else: preset.setdefault("margin_top", None)

    text         = slide.get("text", "")
    subtext      = slide.get("subtext", "")
    accent_words = slide.get("accent_words", [])
    if slide.get("uppercase", preset.get("uppercase", False)):
        text = text.upper()

    # Background
    image_file = slide.get("image")
    if image_file:
        img_path = images_dir / image_file
        if not img_path.exists():
            sys.exit(f"[error] Image not found: {img_path}")
        bg     = Image.open(img_path).convert("RGB")
        canvas = fit_image(bg, W, H).convert("RGBA")
    else:
        canvas = Image.new("RGBA", (W, H), (*COLOR_SCRIM, 255))

    # Optional full/directional scrim (use sparingly — low opacity only)
    scrim_spec = slide.get("scrim", {})
    if scrim_spec:
        canvas = apply_scrim(canvas, scrim_spec.get("opacity", 0.0),
                             scrim_spec.get("direction", "none"))

    # Layout
    font      = load_font(preset["font_path"], preset["font_size"])
    margin_x  = preset["margin_x"]
    max_w     = W - margin_x * 2
    lines     = wrap_text(text, font, max_w)
    _, block_h = measure_block(lines, font, preset["line_spacing"])

    sub_font, sub_lines, sub_block_h = None, [], 0
    if subtext:
        sub_font  = load_font(preset["font_path"], preset["subtext_size"])
        sub_lines = wrap_text(subtext, sub_font, max_w)
        _, sub_block_h = measure_block(sub_lines, sub_font, preset["line_spacing"])

    gap         = preset["subtext_gap"]
    total_block = block_h + (gap + sub_block_h if subtext else 0)

    zone        = slide.get("zone", {})
    zone_top    = int(zone.get("top",    0.0) * H)
    zone_bottom = int(zone.get("bottom", 1.0) * H)
    text_y      = compute_text_y(total_block, preset["valign"],
                                 preset.get("margin_top"), zone_top, zone_bottom)

    # Soft shadow band behind text (replaces heavy scrim)
    use_shadow = slide.get("text_shadow", True) and image_file
    if use_shadow:
        canvas = text_shadow(canvas, text_y, total_block, margin_x)

    # Draw text
    draw = ImageDraw.Draw(canvas)
    cy   = draw_text_block(draw, lines, font, margin_x, text_y,
                           COLOR_TEXT, preset["line_spacing"],
                           accent_words or None)
    if subtext and sub_font:
        cy += gap
        draw_text_block(draw, sub_lines, sub_font, margin_x, cy,
                        COLOR_MUTED, preset["line_spacing"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_path), "PNG", optimize=False)
    print(f"  → {out_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("spec")
    parser.add_argument("--out", default="output")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    if not spec_path.exists():
        sys.exit(f"[error] Spec not found: {spec_path}")

    with open(spec_path) as f:
        carousel = json.load(f)

    images_dir = spec_path.parent / carousel.get("images_dir", "images")
    out_dir    = Path(args.out)

    print(f"Carousel: {carousel.get('title', '(untitled)')}")
    slides = carousel.get("slides", [])
    if not slides:
        sys.exit("[error] No slides in spec.")

    for i, slide in enumerate(slides, start=1):
        print(f"Slide {i}/{len(slides)} [{slide.get('style', 'framework')}]")
        composite_slide(slide, images_dir, out_dir / f"slide-{i}.png")

    print(f"\nDone → {out_dir}/")


if __name__ == "__main__":
    main()
