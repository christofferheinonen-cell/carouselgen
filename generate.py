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
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

W, H = 1080, 1350
MARGIN = 100  # minimum 100px from every canvas edge

COLOR_TEXT   = "#F5F5F5"
COLOR_MUTED  = "#AAAAAA"
COLOR_ACCENT = "#C9A84C"
COLOR_SCRIM  = (10, 10, 10)

FONT_DIR     = Path("/usr/share/fonts/truetype/liberation")
FONT_REGULAR = os.environ.get("CAROUSEL_FONT_REGULAR", str(FONT_DIR / "LiberationSans-Regular.ttf"))
FONT_BOLD    = os.environ.get("CAROUSEL_FONT_BOLD",    str(FONT_DIR / "LiberationSans-Bold.ttf"))

# ── Font sizes by slide role ──────────────────────────────────────────────────
# hook main=72 bold, hook supporting=36, body=42, cta=48
ROLE_SIZES = {
    "hook_main":       dict(bold=True,  size=72,  spacing=1.1,  color=COLOR_TEXT, pad_after=8),
    "hook_supporting": dict(bold=False, size=36,  spacing=1.35, color=COLOR_TEXT, pad_after=0),
    "body":            dict(bold=False, size=42,  spacing=1.4,  color=COLOR_TEXT, pad_after=0),
    "body_emphasis":   dict(bold=True,  size=42,  spacing=1.1,  color=COLOR_TEXT, pad_after=0),
    "cta":             dict(bold=False, size=48,  spacing=1.4,  color=COLOR_TEXT, pad_after=0),
}

# Legacy block type specs (used for non-role slides)
BLOCK_SPECS = {
    "emphasis":  dict(bold=True,  size=72,  spacing=1.1,  color=COLOR_TEXT,  pad_after=8),
    "heading":   dict(bold=True,  size=56,  spacing=1.15, color=COLOR_TEXT,  pad_after=6),
    "body":      dict(bold=False, size=42,  spacing=1.4,  color=COLOR_TEXT,  pad_after=0),
    "sentence":  dict(bold=False, size=42,  spacing=1.4,  color=COLOR_TEXT,  pad_after=28),
    "muted":     dict(bold=False, size=34,  spacing=1.4,  color=COLOR_MUTED, pad_after=0),
    "numbered":  dict(bold=False, size=38,  spacing=1.35, color=COLOR_TEXT,  pad_after=24),
    "spacer":    None,
}


def load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


# ── Color grading ─────────────────────────────────────────────────────────────

def _tone_lut():
    """LUT: lift blacks ~10% (shadow +10), reduce highlights ~15%."""
    lut = []
    for i in range(256):
        t = i / 255.0
        # lift blacks: floor rises from 0 to ~26 at shadow
        # reduce highlights: ceiling drops from 255 to ~217 at highlight
        out = 26 + t * (217 - 26)
        lut.append(int(out))
    return lut


def _cool_cast_lut():
    """Per-channel LUT dicts for a cool/teal shadow cast.
    Dark pixels: reduce R slightly, boost B slightly.
    Bright pixels: no change."""
    r_lut, g_lut, b_lut = [], [], []
    for i in range(256):
        t = i / 255.0
        shadow_weight = max(0.0, 1.0 - t * 3.0)  # only in lower third
        r_lut.append(int(i * (1 - 0.06 * shadow_weight)))
        g_lut.append(int(i * (1 + 0.02 * shadow_weight)))
        b_lut.append(min(255, int(i * (1 + 0.08 * shadow_weight))))
    return r_lut, g_lut, b_lut


_TONE = _tone_lut()
_COOL_R, _COOL_G, _COOL_B = _cool_cast_lut()


def grade_image(img: Image.Image) -> Image.Image:
    """Apply: saturation 60%, tone curve (lift blacks, reduce highlights), cool cast."""
    img = ImageEnhance.Color(img).enhance(0.6)
    r, g, b = img.split()
    r = r.point(_TONE)
    g = g.point(_TONE)
    b = b.point(_TONE)
    img = Image.merge("RGB", (r, g, b))
    r, g, b = img.split()
    r = r.point(_COOL_R)
    g = g.point(_COOL_G)
    b = b.point(_COOL_B)
    return Image.merge("RGB", (r, g, b))


def fit_image(img: Image.Image, w: int, h: int) -> Image.Image:
    r = img.width / img.height
    if r > w / h:
        nw, nh = int(r * h), h
    else:
        nw, nh = w, int(w / r)
    img = img.resize((nw, nh), Image.LANCZOS)
    return img.crop(((nw - w) // 2, (nh - h) // 2,
                     (nw - w) // 2 + w, (nh - h) // 2 + h))


# ── Fixed gradient scrim ──────────────────────────────────────────────────────
SCRIM_FADE = 150   # px fade above/below text band
SCRIM_MAX_ALPHA = 102  # 40% of 255


def apply_text_scrim(canvas: Image.Image, text_y: int, text_bottom: int) -> Image.Image:
    """Fixed gradient: 0→40% opacity rising over 150px into text band, flat at 40%, then 40→0% over 150px below."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw  = ImageDraw.Draw(layer)

    band_top    = text_y - SCRIM_FADE
    band_bottom = text_bottom + SCRIM_FADE

    for y in range(max(0, band_top), min(H, band_bottom)):
        if y < text_y:
            alpha = int((y - band_top) / SCRIM_FADE * SCRIM_MAX_ALPHA)
        elif y <= text_bottom:
            alpha = SCRIM_MAX_ALPHA
        else:
            alpha = int((band_bottom - y) / SCRIM_FADE * SCRIM_MAX_ALPHA)
        draw.line([(0, y), (W, y)], fill=(*COLOR_SCRIM, alpha))

    return Image.alpha_composite(canvas.convert("RGBA"), layer)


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


def _resolve_spec(block: dict, slide_role: str) -> dict:
    """Return the block spec based on slide role and block role/type."""
    btype = block.get("type", "body")
    if btype == "spacer":
        return None

    if slide_role == "hook":
        brole = block.get("role", "supporting")
        return ROLE_SIZES["hook_main"] if brole == "main" else ROLE_SIZES["hook_supporting"]
    elif slide_role == "cta":
        return ROLE_SIZES["cta"]
    else:
        # body slide — use block type to pick spec, but cap at 42px
        spec = BLOCK_SPECS.get(btype, BLOCK_SPECS["body"])
        if btype == "emphasis":
            return ROLE_SIZES["body_emphasis"]
        return spec


# ── Block measurement ─────────────────────────────────────────────────────────

def block_height(block: dict, slide_role: str, is_list: bool) -> int:
    btype = block.get("type", "body")
    if btype == "spacer":
        return block.get("height", 36)

    spec   = _resolve_spec(block, slide_role)
    font   = load_font(spec["bold"], spec["size"])
    max_w  = W - MARGIN * 2

    if btype == "numbered" and is_list:
        n_font = load_font(True, 52)
        n_w    = ImageDraw.Draw(Image.new("RGB", (1, 1))) \
                           .textbbox((0, 0), str(block.get("n", 1)), font=n_font)[2]
        text_x = n_w + 12 + 2 + 12
        lines  = wrap_text(block["text"], font, max_w - text_x)
        h      = max(n_font.size, text_height(lines, font, spec["spacing"]))
    else:
        lines = wrap_text(block["text"], font, max_w)
        h     = text_height(lines, font, spec["spacing"])

    return h + spec.get("pad_after", 0)


# ── Block rendering ───────────────────────────────────────────────────────────

def render_block(draw: ImageDraw.Draw, block: dict, y: int,
                 slide_role: str, is_list: bool) -> int:
    btype = block.get("type", "body")
    if btype == "spacer":
        return y + block.get("height", 36)

    spec  = _resolve_spec(block, slide_role)
    font  = load_font(spec["bold"], spec["size"])
    color = spec["color"]
    max_w = W - MARGIN * 2

    if btype == "numbered" and is_list:
        n_font  = load_font(True, 52)
        n_str   = str(block.get("n", 1))
        dummy   = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        n_w     = dummy.textbbox((0, 0), n_str, font=n_font)[2]
        bar_pad = 12
        bar_x   = MARGIN + n_w + bar_pad
        text_x  = bar_x + 2 + bar_pad
        lines   = wrap_text(block["text"], font, max_w - (text_x - MARGIN))
        text_h  = text_height(lines, font, spec["spacing"])
        total_h = max(n_font.size, text_h)
        n_y = y + (total_h - n_font.size) // 2
        draw.text((MARGIN, n_y), n_str, font=n_font, fill=COLOR_ACCENT)
        bar_top = y + 6
        bar_bot = y + total_h - 6
        draw.rectangle([bar_x, bar_top, bar_x + 2, bar_bot], fill=COLOR_MUTED)
        t_y = y + (total_h - text_h) // 2
        draw_lines(draw, lines, font, text_x, t_y, color, spec["spacing"])
        return y + total_h + spec.get("pad_after", 0)
    else:
        lines = wrap_text(block["text"], font, max_w)
        ny    = draw_lines(draw, lines, font, MARGIN, y, color, spec["spacing"])
        return ny + spec.get("pad_after", 0)


# ── Slide compositor ──────────────────────────────────────────────────────────

def composite_slide(slide: dict, images_dir: Path, out_path: Path, slide_role: str):
    is_list = bool(slide.get("list", False))
    blocks  = slide.get("blocks", [])

    # Background
    image_file = slide.get("image")
    if image_file:
        img_path = images_dir / image_file
        if not img_path.exists():
            sys.exit(f"[error] Image not found: {img_path}")
        raw = Image.open(img_path).convert("RGB")
        raw = grade_image(raw)
        canvas = fit_image(raw, W, H).convert("RGBA")
    else:
        canvas = Image.new("RGBA", (W, H), (*COLOR_SCRIM, 255))

    # Total layout height
    total_h = sum(block_height(b, slide_role, is_list) for b in blocks)

    valign = slide.get("valign", "bottom")
    if valign == "bottom":
        start_y = H - total_h - MARGIN
    elif valign == "top":
        start_y = MARGIN
    else:
        start_y = (H - total_h) // 2

    # Enforce minimum margin on all sides
    start_y = max(MARGIN, min(start_y, H - total_h - MARGIN))

    text_bottom = start_y + total_h

    # Fixed gradient scrim behind text band
    if image_file:
        canvas = apply_text_scrim(canvas, start_y, text_bottom)

    # Render all blocks
    draw = ImageDraw.Draw(canvas)
    cy   = start_y
    for block in blocks:
        cy = render_block(draw, block, cy, slide_role, is_list)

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

    n = len(slides)
    for i, slide in enumerate(slides, start=1):
        if i == 1:
            role = "hook"
        elif i == n:
            role = "cta"
        else:
            role = "body"
        print(f"Slide {i}/{n} [{role}]")
        composite_slide(slide, images_dir, out_dir / f"slide-{i}.png", role)

    print(f"\nDone → {out_dir}/")


if __name__ == "__main__":
    main()
