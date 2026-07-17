#!/usr/bin/env python3
"""
Carousel compositor for thechrishein.com personal brand slides.
Usage: python3 generate.py <carousel.json> [--out <output_dir>]
"""

import argparse
import json
import math
import os
import random
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

W, H   = 1080, 1350
MARGIN = 100

COLOR_TEXT   = "#F5F5F5"
COLOR_MUTED  = "#AAAAAA"
COLOR_ACCENT = "#C9A84C"
COLOR_SCRIM  = (10, 10, 10)

FONT_DIR     = Path("/usr/share/fonts/truetype/liberation")
FONT_REGULAR = os.environ.get("CAROUSEL_FONT_REGULAR", str(FONT_DIR / "LiberationSans-Regular.ttf"))
FONT_BOLD    = os.environ.get("CAROUSEL_FONT_BOLD",    str(FONT_DIR / "LiberationSans-Bold.ttf"))

# ── Block specs ───────────────────────────────────────────────────────────────
# hook_main / hook_sup driven by block["role"] on the hook (first) slide only.
# key  = dominant single phrase on a body slide (larger, bold)
# body = supporting text on a body slide (smaller, regular)
BLOCK_SPECS = {
    "hook_main":  dict(bold=True,  size=72, spacing=1.05, color=COLOR_TEXT,  pad_after=6),
    "hook_sup":   dict(bold=False, size=36, spacing=1.3,  color=COLOR_TEXT,  pad_after=0),
    "key":        dict(bold=True,  size=58, spacing=1.1,  color=COLOR_TEXT,  pad_after=12),
    "heading":    dict(bold=True,  size=52, spacing=1.1,  color=COLOR_TEXT,  pad_after=8),
    "body":       dict(bold=False, size=38, spacing=1.45, color=COLOR_TEXT,  pad_after=18),
    "sentence":   dict(bold=False, size=38, spacing=1.45, color=COLOR_TEXT,  pad_after=28),
    "muted":      dict(bold=False, size=30, spacing=1.4,  color=COLOR_MUTED, pad_after=0),
    "numbered":   dict(bold=False, size=38, spacing=1.35, color=COLOR_TEXT,  pad_after=22),
    "cta":        dict(bold=False, size=48, spacing=1.4,  color=COLOR_TEXT,  pad_after=20),
    "spacer":     None,
}


def load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


# ── Color grading ─────────────────────────────────────────────────────────────

def _tone_lut():
    return [int(26 + i / 255.0 * (217 - 26)) for i in range(256)]


def _cool_cast_luts():
    r_lut, g_lut, b_lut = [], [], []
    for i in range(256):
        t = i / 255.0
        sw = max(0.0, 1.0 - t * 3.0)
        r_lut.append(int(i * (1 - 0.06 * sw)))
        g_lut.append(int(i * (1 + 0.02 * sw)))
        b_lut.append(min(255, int(i * (1 + 0.08 * sw))))
    return r_lut, g_lut, b_lut


_TONE              = _tone_lut()
_COOL_R, _COOL_G, _COOL_B = _cool_cast_luts()


def grade_image(img: Image.Image) -> Image.Image:
    img = ImageEnhance.Color(img).enhance(0.6)
    r, g, b = img.split()
    r, g, b = r.point(_TONE), g.point(_TONE), b.point(_TONE)
    img = Image.merge("RGB", (r, g, b))
    r, g, b = img.split()
    return Image.merge("RGB", (r.point(_COOL_R), g.point(_COOL_G), b.point(_COOL_B)))


def fit_image(img: Image.Image, w: int, h: int) -> Image.Image:
    r = img.width / img.height
    nw, nh = (int(r * h), h) if r > w / h else (w, int(w / r))
    img = img.resize((nw, nh), Image.LANCZOS)
    return img.crop(((nw - w) // 2, (nh - h) // 2,
                     (nw - w) // 2 + w, (nh - h) // 2 + h))


# ── Fixed gradient scrim ──────────────────────────────────────────────────────
SCRIM_FADE     = 150
SCRIM_MAX_ALPHA = 102  # 40 % opacity


def apply_text_scrim(canvas: Image.Image, text_y: int, text_bottom: int) -> Image.Image:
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


# ── Text helpers ──────────────────────────────────────────────────────────────

_dummy_draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Honor explicit \n breaks; word-wrap within each segment."""
    lines = []
    for segment in text.split("\n"):
        words, cur = segment.split(), ""
        for word in words:
            cand = (cur + " " + word).strip()
            if _dummy_draw.textbbox((0, 0), cand, font=font)[2] <= max_w:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        elif not segment:          # empty segment = blank line intent
            lines.append("")
    return lines or [""]


def text_height(lines: list[str], font: ImageFont.FreeTypeFont, spacing: float) -> int:
    if not lines:
        return 0
    lh = font.size
    return int(lh * spacing) * (len(lines) - 1) + lh


def draw_lines(draw: ImageDraw.Draw, lines: list[str],
               font: ImageFont.FreeTypeFont, x: int, y: int,
               color: str, spacing: float) -> tuple[int, tuple]:
    """Draw lines; returns (new_y, (x1,y1,x2,y2) bbox of all drawn text)."""
    lh    = font.size
    x1 = x
    y1 = y
    x2 = x
    for i, line in enumerate(lines):
        draw.text((x, y), line, font=font, fill=color)
        bb = _dummy_draw.textbbox((x, y), line, font=font)
        x2 = max(x2, bb[2])
        y += int(lh * spacing)
    y2 = y1 + text_height(lines, font, spacing)
    return y, (x1, y1, x2, y2)


# ── Sketch-style annotation drawing ──────────────────────────────────────────

def _sketch_line(draw, p1, p2, color, width=3, seed=0):
    rng  = random.Random(seed)
    segs = 18
    px, py = p1
    for i in range(1, segs + 1):
        t  = i / segs
        nx = p1[0] + (p2[0] - p1[0]) * t + rng.randint(-2, 2)
        ny = p1[1] + (p2[1] - p1[1]) * t + rng.randint(-2, 2)
        draw.line([(px, py), (nx, ny)], fill=color, width=width)
        px, py = nx, ny


def draw_annotation(draw: ImageDraw.Draw, ann_type: str,
                    bbox: tuple, seed: int = 7):
    x1, y1, x2, y2 = bbox
    rng = random.Random(seed)

    if ann_type == "underline":
        uy   = y2 + 6 + rng.randint(0, 3)
        _sketch_line(draw, (x1, uy), (x2, uy), COLOR_ACCENT, width=3, seed=seed)
        # second slightly offset stroke for weight
        _sketch_line(draw, (x1, uy + 4), (x2, uy + 4),
                     COLOR_ACCENT + "99", width=2, seed=seed + 1)

    elif ann_type == "circle":
        pad = 16
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        rx, ry = (x2 - x1) / 2 + pad, (y2 - y1) / 2 + pad
        n      = 44
        pts    = []
        for i in range(n + 2):
            angle  = 2 * math.pi * i / n - math.pi / 2
            jitter = rng.uniform(0.92, 1.08)
            jx     = rng.randint(-3, 3)
            jy     = rng.randint(-3, 3)
            pts.append((cx + rx * jitter * math.cos(angle) + jx,
                        cy + ry * jitter * math.sin(angle) + jy))
        for i in range(len(pts) - 1):
            draw.line([pts[i], pts[i + 1]], fill=COLOR_ACCENT, width=3)

    elif ann_type == "arrow":
        # Curved arrow from left side pointing right toward text
        ax   = x1 - 60
        ay   = (y1 + y2) // 2
        tip  = (x1 - 8, ay)
        # shaft
        _sketch_line(draw, (ax - 40, ay - 20), tip, COLOR_ACCENT, width=3, seed=seed)
        # arrowhead two strokes
        _sketch_line(draw, tip, (tip[0] + 18, tip[1] - 14),
                     COLOR_ACCENT, width=3, seed=seed + 2)
        _sketch_line(draw, tip, (tip[0] + 18, tip[1] + 14),
                     COLOR_ACCENT, width=3, seed=seed + 3)


# ── Resolve block spec ────────────────────────────────────────────────────────

def _spec(block: dict, is_hook: bool) -> dict:
    btype = block.get("type", "body")
    if btype == "spacer":
        return None
    if is_hook:
        role = block.get("role", "supporting")
        return BLOCK_SPECS["hook_main"] if role == "main" else BLOCK_SPECS["hook_sup"]
    return BLOCK_SPECS.get(btype, BLOCK_SPECS["body"])


# ── Block measurement ─────────────────────────────────────────────────────────

def block_height(block: dict, is_hook: bool, is_list: bool) -> int:
    btype = block.get("type", "body")
    if btype == "spacer":
        return block.get("height", 36)

    sp    = _spec(block, is_hook)
    font  = load_font(sp["bold"], sp["size"])
    max_w = W - MARGIN * 2

    if btype == "numbered" and is_list:
        n_font = load_font(True, 48)
        n_w    = _dummy_draw.textbbox((0, 0), str(block.get("n", 1)), font=n_font)[2]
        text_x = n_w + 12 + 2 + 12
        lines  = wrap_text(block["text"], font, max_w - text_x)
        h      = max(n_font.size, text_height(lines, font, sp["spacing"]))
    else:
        lines = wrap_text(block["text"], font, max_w)
        h     = text_height(lines, font, sp["spacing"])

    return h + sp["pad_after"]


# ── Block rendering ───────────────────────────────────────────────────────────

def render_block(draw: ImageDraw.Draw, block: dict, y: int,
                 is_hook: bool, is_list: bool) -> tuple[int, tuple | None]:
    """Returns (new_y, text_bbox_or_None)."""
    btype = block.get("type", "body")
    if btype == "spacer":
        return y + block.get("height", 36), None

    sp    = _spec(block, is_hook)
    font  = load_font(sp["bold"], sp["size"])
    color = sp["color"]
    max_w = W - MARGIN * 2

    if btype == "numbered" and is_list:
        n_font  = load_font(True, 48)
        n_str   = str(block.get("n", 1))
        n_w     = _dummy_draw.textbbox((0, 0), n_str, font=n_font)[2]
        bar_pad = 12
        bar_x   = MARGIN + n_w + bar_pad
        text_x  = bar_x + 2 + bar_pad

        lines  = wrap_text(block["text"], font, max_w - (text_x - MARGIN))
        text_h = text_height(lines, font, sp["spacing"])
        tot_h  = max(n_font.size, text_h)

        n_y = y + (tot_h - n_font.size) // 2
        draw.text((MARGIN, n_y), n_str, font=n_font, fill=COLOR_ACCENT)
        draw.rectangle([bar_x, y + 6, bar_x + 2, y + tot_h - 6], fill=COLOR_MUTED)
        t_y = y + (tot_h - text_h) // 2
        _, bbox = draw_lines(draw, lines, font, text_x, t_y, color, sp["spacing"])
        return y + tot_h + sp["pad_after"], bbox

    else:
        lines  = wrap_text(block["text"], font, max_w)
        new_y, bbox = draw_lines(draw, lines, font, MARGIN, y, color, sp["spacing"])
        return new_y + sp["pad_after"], bbox


# ── Slide compositor ──────────────────────────────────────────────────────────

def composite_slide(slide: dict, images_dir: Path, out_path: Path,
                    is_hook: bool, is_cta: bool):
    is_list = bool(slide.get("list", False))
    blocks  = slide.get("blocks", [])

    image_file = slide.get("image")
    if image_file:
        img_path = images_dir / image_file
        if not img_path.exists():
            sys.exit(f"[error] Image not found: {img_path}")
        raw    = grade_image(Image.open(img_path).convert("RGB"))
        canvas = fit_image(raw, W, H).convert("RGBA")
    else:
        canvas = Image.new("RGBA", (W, H), (*COLOR_SCRIM, 255))

    total_h = sum(block_height(b, is_hook, is_list) for b in blocks)

    valign  = slide.get("valign", "bottom")
    if valign == "bottom":
        start_y = H - total_h - MARGIN
    elif valign == "top":
        start_y = MARGIN
    else:
        start_y = (H - total_h) // 2
    start_y = max(MARGIN, min(start_y, H - total_h - MARGIN))

    if image_file:
        canvas = apply_text_scrim(canvas, start_y, start_y + total_h)

    draw = ImageDraw.Draw(canvas)
    cy   = start_y
    annotations = []

    for block in blocks:
        prev_y   = cy
        cy, bbox = render_block(draw, block, cy, is_hook, is_list)
        ann      = block.get("annotation")
        if ann and bbox:
            annotations.append((ann, bbox))

    for ann_type, bbox in annotations:
        draw_annotation(draw, ann_type, bbox)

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

    n = len(slides)
    for i, slide in enumerate(slides, start=1):
        is_hook = (i == 1)
        is_cta  = (i == n)
        print(f"Slide {i}/{n} [{'hook' if is_hook else 'cta' if is_cta else 'body'}]")
        composite_slide(slide, images_dir, out_dir / f"slide-{i}.png", is_hook, is_cta)

    print(f"\nDone → {out_dir}/")


if __name__ == "__main__":
    main()
