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

W, H = 1080, 1350

COLOR_TEXT   = "#F5F5F5"
COLOR_MUTED  = "#AAAAAA"
COLOR_ACCENT = "#C9A84C"
COLOR_SCRIM  = (10, 10, 10)

FONT_DIR     = Path("/usr/share/fonts/truetype/liberation")
FONT_REGULAR = os.environ.get("CAROUSEL_FONT_REGULAR", str(FONT_DIR / "LiberationSans-Regular.ttf"))
FONT_BOLD    = os.environ.get("CAROUSEL_FONT_BOLD",    str(FONT_DIR / "LiberationSans-Bold.ttf"))


# ── Block type specs ─────────────────────────────────────────────────────────
# Each block type defines its own font, size, color, and bottom padding.
# 'sentence' is like 'body' but adds visual breathing room after it.
BLOCK_SPECS = {
    "emphasis":  dict(bold=True,  size=80,  spacing=1.1,  color=COLOR_TEXT,  pad_after=6),
    "heading":   dict(bold=True,  size=56,  spacing=1.15, color=COLOR_TEXT,  pad_after=4),
    "body":      dict(bold=False, size=44,  spacing=1.4,  color=COLOR_TEXT,  pad_after=0),
    "sentence":  dict(bold=False, size=44,  spacing=1.4,  color=COLOR_TEXT,  pad_after=32),
    "muted":     dict(bold=False, size=34,  spacing=1.4,  color=COLOR_MUTED, pad_after=0),
    "numbered":  dict(bold=False, size=40,  spacing=1.35, color=COLOR_TEXT,  pad_after=28),
    "spacer":    None,
}


def load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def fit_image(img: Image.Image, w: int, h: int) -> Image.Image:
    r = img.width / img.height
    if r > w / h:
        nw, nh = int(r * h), h
    else:
        nw, nh = w, int(w / r)
    img = img.resize((nw, nh), Image.LANCZOS)
    return img.crop(((nw - w) // 2, (nh - h) // 2,
                     (nw - w) // 2 + w, (nh - h) // 2 + h))


def apply_scrim(canvas: Image.Image, opacity: float, direction: str) -> Image.Image:
    if not opacity or direction == "none":
        return canvas
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(layer)
    a     = int(opacity * 255)
    if direction == "full":
        draw.rectangle([0, 0, W, H], fill=(*COLOR_SCRIM, a))
    elif direction == "bottom":
        fs = int(H * 0.4)
        for y in range(fs, H):
            draw.line([(0, y), (W, y)],
                      fill=(*COLOR_SCRIM, int((y - fs) / (H - fs) * a)))
    elif direction == "top":
        fe = int(H * 0.55)
        for y in range(fe):
            draw.line([(0, y), (W, y)],
                      fill=(*COLOR_SCRIM, int((1 - y / fe) * a)))
    return Image.alpha_composite(canvas.convert("RGBA"), layer)


def soft_shadow(canvas: Image.Image, y0: int, y1: int,
                strength: int = 170, feather: int = 90) -> Image.Image:
    """Localized gradient shadow behind the text area only."""
    ey0, ey1 = max(0, y0 - feather), min(H, y1 + feather)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(layer)
    for y in range(ey0, ey1):
        t = min((y - ey0) / max(feather, 1), (ey1 - y) / max(feather, 1), 1.0)
        draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, int(t * strength)))
    blurred = Image.alpha_composite(canvas.convert("RGBA"), layer) \
                   .filter(ImageFilter.GaussianBlur(28))
    mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(mask).rectangle([0, ey0, W, ey1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(45))
    out  = canvas.convert("RGBA").copy()
    out.paste(blurred, mask=mask)
    return out


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    words, lines, cur = text.split(), [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if dummy.textbbox((0, 0), cand, font=font)[2] <= max_w:
            cur = cand
        else:
            if cur: lines.append(cur)
            cur = w
    if cur: lines.append(cur)
    return lines


def text_height(lines: list[str], font: ImageFont.FreeTypeFont, spacing: float) -> int:
    if not lines: return 0
    lh = font.size
    return int(lh * spacing) * (len(lines) - 1) + lh


def draw_lines(draw: ImageDraw.Draw, lines: list[str],
               font: ImageFont.FreeTypeFont, x: int, y: int,
               color: str, spacing: float) -> int:
    lh = font.size
    for line in lines:
        draw.text((x, y), line, font=font, fill=color)
        y += int(lh * spacing)
    return y


# ── Block measurement ────────────────────────────────────────────────────────

def block_height(block: dict, margin_x: int) -> int:
    btype = block.get("type", "body")
    if btype == "spacer":
        return block.get("height", 36)

    spec  = BLOCK_SPECS.get(btype, BLOCK_SPECS["body"])
    font  = load_font(spec["bold"], spec["size"])
    max_w = W - margin_x * 2

    if btype == "numbered":
        n_font = load_font(True, 58)
        n_w    = ImageDraw.Draw(Image.new("RGB", (1, 1))) \
                           .textbbox((0, 0), str(block.get("n", 1)), font=n_font)[2]
        text_x = n_w + 14 + 2 + 14   # num + pad + bar + pad
        lines  = wrap_text(block["text"], font, max_w - text_x)
        h      = max(n_font.size, text_height(lines, font, spec["spacing"]))
    else:
        lines = wrap_text(block["text"], font, max_w)
        h     = text_height(lines, font, spec["spacing"])

    return h + spec["pad_after"]


# ── Block rendering ──────────────────────────────────────────────────────────

def render_block(draw: ImageDraw.Draw, block: dict, margin_x: int, y: int) -> int:
    btype = block.get("type", "body")
    if btype == "spacer":
        return y + block.get("height", 36)

    spec  = BLOCK_SPECS.get(btype, BLOCK_SPECS["body"])
    font  = load_font(spec["bold"], spec["size"])
    color = spec["color"]
    max_w = W - margin_x * 2

    if btype == "numbered":
        n_font = load_font(True, 58)
        n_str  = str(block.get("n", 1))
        dummy  = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        n_w    = dummy.textbbox((0, 0), n_str, font=n_font)[2]

        bar_pad = 14
        bar_x   = margin_x + n_w + bar_pad
        text_x  = bar_x + 2 + bar_pad

        lines   = wrap_text(block["text"], font, max_w - (text_x - margin_x))
        text_h  = text_height(lines, font, spec["spacing"])
        total_h = max(n_font.size, text_h)

        # Number
        n_y = y + (total_h - n_font.size) // 2
        draw.text((margin_x, n_y), n_str, font=n_font, fill=COLOR_ACCENT)
        # Vertical bar
        bar_top = y + 6
        bar_bot = y + total_h - 6
        draw.rectangle([bar_x, bar_top, bar_x + 2, bar_bot], fill=COLOR_MUTED)
        # Text
        t_y = y + (total_h - text_h) // 2
        draw_lines(draw, lines, font, text_x, t_y, color, spec["spacing"])

        return y + total_h + spec["pad_after"]

    else:
        lines = wrap_text(block["text"], font, max_w)
        ny    = draw_lines(draw, lines, font, margin_x, y, color, spec["spacing"])
        return ny + spec["pad_after"]


# ── Slide compositor ─────────────────────────────────────────────────────────

def composite_slide(slide: dict, images_dir: Path, out_path: Path):
    margin_x = slide.get("margin_x", 72)
    blocks   = slide.get("blocks", [])

    # Background
    image_file = slide.get("image")
    if image_file:
        img_path = images_dir / image_file
        if not img_path.exists():
            sys.exit(f"[error] Image not found: {img_path}")
        canvas = fit_image(Image.open(img_path).convert("RGB"), W, H).convert("RGBA")
    else:
        canvas = Image.new("RGBA", (W, H), (*COLOR_SCRIM, 255))

    # Optional directional scrim
    scrim = slide.get("scrim", {})
    if scrim:
        canvas = apply_scrim(canvas, scrim.get("opacity", 0), scrim.get("direction", "none"))

    # Total layout height
    total_h = sum(block_height(b, margin_x) for b in blocks)

    valign = slide.get("valign", "bottom")
    if valign == "bottom":
        start_y = H - total_h - 108
    elif valign == "top":
        start_y = 90
    else:
        start_y = (H - total_h) // 2
    start_y = max(60, min(start_y, H - total_h - 60))

    # Localized shadow behind text
    if slide.get("text_shadow", True) and image_file:
        canvas = soft_shadow(canvas, start_y, start_y + total_h)

    # Render all blocks
    draw = ImageDraw.Draw(canvas)
    cy   = start_y
    for block in blocks:
        cy = render_block(draw, block, margin_x, cy)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_path), "PNG", optimize=False)
    print(f"  → {out_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("spec")
    parser.add_argument("--out", default="output")
    args   = parser.parse_args()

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
        print(f"Slide {i}/{len(slides)}")
        composite_slide(slide, images_dir, out_dir / f"slide-{i}.png")

    print(f"\nDone → {out_dir}/")


if __name__ == "__main__":
    main()
