#!/usr/bin/env python3
"""
Carousel compositor for thechrishein.com personal brand slides.
Usage: python3 generate.py <carousel.json> [--out <output_dir>]
"""

import argparse
import json
import os
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Canvas
W, H = 1080, 1350

# Palette
COLOR_TEXT       = "#F5F5F5"
COLOR_MUTED      = "#888888"
COLOR_ACCENT     = "#C9A84C"   # warm gold placeholder — replace with exact hex from site
COLOR_SCRIM      = (10, 10, 10)

# Font paths (Liberation Sans — grotesque placeholder until real font provided)
FONT_DIR = Path("/usr/share/fonts/truetype/liberation")
FONT_REGULAR = str(FONT_DIR / "LiberationSans-Regular.ttf")
FONT_BOLD    = str(FONT_DIR / "LiberationSans-Bold.ttf")

# Drop-in replacement: when Chris provides the real font family, set these env vars:
#   CAROUSEL_FONT_REGULAR=/path/to/Font-Regular.ttf
#   CAROUSEL_FONT_BOLD=/path/to/Font-Bold.ttf
FONT_REGULAR = os.environ.get("CAROUSEL_FONT_REGULAR", FONT_REGULAR)
FONT_BOLD    = os.environ.get("CAROUSEL_FONT_BOLD",    FONT_BOLD)

# Slide style presets
#   hook       — heavy bold, large scale, high impact (e.g. stat/hook slides)
#   framework  — medium weight, structured, consistent left-alignment
#   reflective — lighter weight, smaller scale, breathing room
STYLE_PRESETS = {
    "hook": {
        "font_path":   FONT_BOLD,
        "font_size":   108,
        "line_spacing": 1.1,
        "margin_x":    72,
        "margin_top":  None,   # centred vertically by default
        "valign":      "center",
        "tracking":    -1,     # tight
        "uppercase":   False,  # set True in JSON per-slide if desired
        "subtext_size": 48,
    },
    "framework": {
        "font_path":   FONT_BOLD,
        "font_size":   72,
        "line_spacing": 1.25,
        "margin_x":    80,
        "margin_top":  None,
        "valign":      "center",
        "tracking":    0,
        "uppercase":   False,
        "subtext_size": 42,
    },
    "reflective": {
        "font_path":   FONT_REGULAR,
        "font_size":   56,
        "line_spacing": 1.45,
        "margin_x":    96,
        "margin_top":  None,
        "valign":      "center",
        "tracking":    0,
        "uppercase":   False,
        "subtext_size": 36,
    },
}

VALID_STYLES = set(STYLE_PRESETS.keys())


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        print(f"[warn] Font not found: {path} — falling back to default", file=sys.stderr)
        return ImageFont.load_default()


def fit_image(img: Image.Image, w: int, h: int) -> Image.Image:
    """Cover-fit: scale to fill canvas, centre-crop."""
    img_ratio  = img.width / img.height
    canvas_ratio = w / h
    if img_ratio > canvas_ratio:
        # image is wider — fit by height
        new_h = h
        new_w = int(img_ratio * h)
    else:
        # image is taller — fit by width
        new_w = w
        new_h = int(w / img_ratio)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - w) // 2
    top  = (new_h - h) // 2
    return img.crop((left, top, left + w, top + h))


def apply_scrim(canvas: Image.Image, opacity: float, direction: str = "full") -> Image.Image:
    """
    Add a dark scrim for text legibility.
    direction: 'full' | 'top' | 'bottom' | 'left'
    opacity: 0.0–1.0
    """
    scrim = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(scrim)

    alpha = int(opacity * 255)

    if direction == "full":
        draw.rectangle([0, 0, W, H], fill=(*COLOR_SCRIM, alpha))
    elif direction == "bottom":
        # gradient: transparent top → dark bottom
        for y in range(H):
            t = max(0.0, (y - H * 0.35) / (H * 0.65))
            a = int(t * alpha)
            draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, a))
    elif direction == "top":
        for y in range(H):
            t = max(0.0, 1.0 - y / (H * 0.55))
            a = int(t * alpha)
            draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, a))
    elif direction == "left":
        for x in range(W):
            t = max(0.0, 1.0 - x / (W * 0.65))
            a = int(t * alpha)
            draw.line([(x, 0), (x, H)], fill=(*COLOR_SCRIM, a))

    return Image.alpha_composite(canvas.convert("RGBA"), scrim)


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Word-wrap text to fit max_width pixels."""
    words  = text.split()
    lines  = []
    current = ""
    dummy  = Image.new("RGB", (1, 1))
    d      = ImageDraw.Draw(dummy)

    for word in words:
        candidate = (current + " " + word).strip()
        bbox = d.textbbox((0, 0), candidate, font=font)
        if bbox[2] <= max_width:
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
    dummy = Image.new("RGB", (1, 1))
    d     = ImageDraw.Draw(dummy)
    max_w = 0
    total_h = 0
    line_h  = font.size
    for i, line in enumerate(lines):
        bbox  = d.textbbox((0, 0), line, font=font)
        max_w = max(max_w, bbox[2])
        total_h += int(line_h * line_spacing) if i < len(lines) - 1 else line_h
    return max_w, total_h


def draw_text_block(draw: ImageDraw.Draw, lines: list[str], font: ImageFont.FreeTypeFont,
                    x: int, y: int, color: str, line_spacing: float,
                    accent_words: list[str] | None = None,
                    accent_color: str = COLOR_ACCENT) -> int:
    """Draw wrapped lines, returns the y coordinate after the last line."""
    line_h = font.size
    cy     = y
    for line in lines:
        if accent_words:
            _draw_line_with_accents(draw, line, font, x, cy, color, accent_words, accent_color)
        else:
            draw.text((x, cy), line, font=font, fill=color)
        cy += int(line_h * line_spacing)
    return cy


def _draw_line_with_accents(draw: ImageDraw.Draw, line: str, font: ImageFont.FreeTypeFont,
                             x: int, y: int, color: str,
                             accent_words: list[str], accent_color: str):
    """Render a line word-by-word, colouring accent words differently."""
    dummy = Image.new("RGB", (1, 1))
    d     = ImageDraw.Draw(dummy)
    cx    = x
    for i, word in enumerate(line.split(" ")):
        fill = accent_color if word.strip(".,!?:;\"'") in accent_words else color
        draw.text((cx, y), word, font=font, fill=fill)
        bbox = d.textbbox((0, 0), word + " ", font=font)
        cx  += bbox[2]


def compute_text_y(block_h: int, valign: str, margin_top: int | None,
                   content_area_top: int = 0, content_area_bottom: int = H) -> int:
    """Return the y-start for the text block."""
    if margin_top is not None:
        return margin_top
    area_h = content_area_bottom - content_area_top
    if valign == "center":
        return content_area_top + (area_h - block_h) // 2
    elif valign == "top":
        return content_area_top + 80
    elif valign == "bottom":
        return content_area_bottom - block_h - 80
    return content_area_top + (area_h - block_h) // 2


def composite_slide(slide: dict, images_dir: Path, out_path: Path):
    style_key = slide.get("style", "framework")
    if style_key not in VALID_STYLES:
        print(f"[warn] Unknown style '{style_key}', falling back to 'framework'", file=sys.stderr)
        style_key = "framework"

    preset = dict(STYLE_PRESETS[style_key])

    # Per-slide overrides
    if "font_size" in slide:
        preset["font_size"] = slide["font_size"]
    if "valign" in slide:
        preset["valign"] = slide["valign"]
    if "margin_top" in slide:
        preset["margin_top"] = slide["margin_top"]

    text     = slide.get("text", "")
    subtext  = slide.get("subtext", "")
    uppercase = slide.get("uppercase", preset.get("uppercase", False))
    accent_words = slide.get("accent_words", [])

    if uppercase:
        text = text.upper()

    # Background image
    image_file = slide.get("image")
    if image_file:
        img_path = images_dir / image_file
        if not img_path.exists():
            print(f"[error] Image not found: {img_path}", file=sys.stderr)
            sys.exit(1)
        bg = Image.open(img_path).convert("RGB")
        bg = fit_image(bg, W, H)
        canvas = bg.convert("RGBA")
    else:
        # No image provided — solid near-black background
        canvas = Image.new("RGBA", (W, H), (*COLOR_SCRIM, 255))

    # Scrim
    scrim_spec = slide.get("scrim")
    if scrim_spec:
        direction = scrim_spec.get("direction", "full")
        opacity   = scrim_spec.get("opacity", 0.55)
        canvas    = apply_scrim(canvas, opacity, direction)
    elif image_file:
        # Default: light full scrim so text always legible
        canvas = apply_scrim(canvas, 0.45, "full")

    # Typography
    font_path = slide.get("font_path", preset["font_path"])
    font_size = preset["font_size"]
    font      = load_font(font_path, font_size)

    margin_x  = preset["margin_x"]
    max_w     = W - margin_x * 2
    lines     = wrap_text(text, font, max_w)

    _, block_h = measure_block(lines, font, preset["line_spacing"])

    # Subtext
    sub_font   = None
    sub_lines  = []
    sub_block_h = 0
    sub_gap    = int(font_size * 0.6)
    if subtext:
        sub_font  = load_font(preset["font_path"], preset["subtext_size"])
        sub_lines = wrap_text(subtext, sub_font, max_w)
        _, sub_block_h = measure_block(sub_lines, sub_font, preset["line_spacing"])

    total_block_h = block_h + (sub_gap + sub_block_h if subtext else 0)

    # Layout zones from per-slide notes
    zone = slide.get("zone", {})
    content_top    = int(zone.get("top",    0.0) * H)
    content_bottom = int(zone.get("bottom", 1.0) * H)

    text_y = compute_text_y(
        total_block_h, preset["valign"], preset["margin_top"],
        content_top, content_bottom
    )

    draw = ImageDraw.Draw(canvas)
    cy   = draw_text_block(draw, lines, font, margin_x, text_y,
                           COLOR_TEXT, preset["line_spacing"],
                           accent_words or None, COLOR_ACCENT)

    if subtext and sub_font:
        cy += sub_gap
        draw_text_block(draw, sub_lines, sub_font, margin_x, cy,
                        COLOR_MUTED, preset["line_spacing"])

    # Save
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_path), "PNG", optimize=False)
    print(f"  → {out_path}")


def main():
    parser = argparse.ArgumentParser(description="Composite carousel slides.")
    parser.add_argument("spec", help="Path to carousel JSON spec file")
    parser.add_argument("--out", default="output", help="Output directory (default: ./output)")
    args = parser.parse_args()

    spec_path  = Path(args.spec)
    if not spec_path.exists():
        print(f"[error] Spec file not found: {spec_path}", file=sys.stderr)
        sys.exit(1)

    with open(spec_path) as f:
        carousel = json.load(f)

    images_dir = spec_path.parent / carousel.get("images_dir", "images")
    out_dir    = Path(args.out)

    print(f"Carousel: {carousel.get('title', '(untitled)')}")
    print(f"Images:   {images_dir}")
    print(f"Output:   {out_dir}")
    print()

    slides = carousel.get("slides", [])
    if not slides:
        print("[error] No slides found in spec.", file=sys.stderr)
        sys.exit(1)

    for i, slide in enumerate(slides, start=1):
        out_path = out_dir / f"slide-{i}.png"
        print(f"Slide {i}/{len(slides)} [{slide.get('style', 'framework')}]")
        composite_slide(slide, images_dir, out_path)

    print(f"\nDone. {len(slides)} slides → {out_dir}/")


if __name__ == "__main__":
    main()
