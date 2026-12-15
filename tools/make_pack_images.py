#!/usr/bin/env python3
"""Generate MediNearby's original local pack illustrations (stdlib only).

    python tools/make_pack_images.py

Writes one 600x600 SVG per seeded SKU to ``app/static/products/<SKU>.svg``
plus ``fallback-<kind>.svg`` for every shape kind in
``app.catalog.product_image_kind``, so an item added later (add_product.py /
CSV import) still gets a sensible image before anyone reruns this script.

Everything drawn here is an original, generic illustration made from the
catalog's own fields (name, composition, dosage form, pack size, category,
prescription flag). No external images, no retailer or manufacturer artwork
or logos, and nothing invented: no manufacturer, MRP, discount, barcode or
product claim appears on a pack. Every image says, discreetly, that it is a
pack illustration and the actual pack may vary.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
CATALOG_JSON = ROOT / "app" / "data" / "medicine_catalog.json"
OUT = ROOT / "app" / "static" / "products"

# Load app/catalog.py directly (not via the app package, whose __init__
# imports Flask) so the shape routing here can never drift from the API's.
_spec = importlib.util.spec_from_file_location(
    "medinearby_catalog", ROOT / "app" / "catalog.py")
_catalog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_catalog)
product_image_kind = _catalog.product_image_kind

NAVY = "#0a2239"
INK = "#16324f"
GREY = "#5d7080"
FONT = "Arial, Helvetica, sans-serif"

# Muted, professional accents per category; the SKU hash picks one, so a
# shelf of one category is coherent without being identical. Colours are
# MediNearby's own family, never a real brand's pack colours.
PALETTES = {
    "Pain & fever": ("#d95d43", "#008a68", "#1976b8"),
    "Pain Relief": ("#c8503f", "#0b7285", "#cf7a1d"),
    "Allergy": ("#5b63b8", "#0b8a7a", "#7c5cbf"),
    "Antibiotics": ("#1976b8", "#008a68", "#385a9e"),
    "Blood pressure & heart": ("#b84a5e", "#1d6fb8", "#0b7285"),
    "Diabetes": ("#0b7285", "#1976b8", "#4c8c4a"),
    "Digestive & ORS": ("#4c8c4a", "#cf7a1d", "#008a68"),
    "Vitamins": ("#cf7a1d", "#4c8c4a", "#b8860b"),
    "First Aid": ("#c2524f", "#0b7285", "#1976b8"),
    "First aid & topical": ("#c2524f", "#0b7285", "#1976b8"),
    "Health Devices": ("#1d4e6e", "#0b7285", "#385a9e"),
    "Personal Care": ("#b65c7d", "#7c6bb3", "#0b8a7a"),
    "Baby & Mother Care": ("#4f8fc0", "#c47b9b", "#4f9a80"),
    "Daily Essentials": ("#0b8a7a", "#1976b8", "#cf7a1d"),
    "Cold & Cough": ("#0b7285", "#385a9e", "#008a68"),
    "Blocked - controlled": ("#5a6b7a",),
}
DEFAULT_PALETTE = ("#008a68", "#1976b8", "#5b63b8")


def mix(colour: str, other: str, amount: float) -> str:
    a = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(
        f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


class Palette:
    def __init__(self, accent: str):
        self.accent = accent
        self.deep = mix(accent, NAVY, 0.42)
        self.mid = mix(accent, "#ffffff", 0.55)
        self.light = mix(accent, "#ffffff", 0.86)
        self.tint = mix(accent, "#ffffff", 0.93)


def palette_for(item: dict) -> Palette:
    options = PALETTES.get(item.get("category", ""), DEFAULT_PALETTE)
    digest = int(hashlib.md5(str(item.get("sku", "")).encode()).hexdigest(), 16)
    return Palette(options[digest % len(options)])


# ---------------------------------------------------------------- text fitting
_NARROW = {"i": .30, "l": .30, "j": .32, "I": .34, ".": .30, ",": .30,
           ":": .32, ";": .32, "|": .30, "!": .34, "'": .28, "f": .35,
           "t": .39, "r": .41, "-": .39, "(": .39, ")": .39, "/": .36,
           " ": .30, "·": .30, "J": .48, "L": .58, "E": .63, "F": .60,
           "s": .54, "z": .53, "c": .55, "x": .56, "v": .56, "y": .57,
           "k": .57, "a": .58, "e": .57, "g": .60, "o": .61, "%": .92,
           "+": .62, "&": .78, "m": .90, "w": .82, "M": .92, "W": .96}


def text_width(s: str, size: float, weight: int = 700, spacing: float = 0) -> float:
    total = 0.0
    for ch in s:
        if ch in _NARROW:
            total += _NARROW[ch]
        elif ch.isdigit():
            total += .58
        elif ch.isupper():
            total += .74
        else:
            total += .62
    # Conservative: DejaVu Sans (a common Arial stand-in) runs wide.
    return total * size * (1.07 if weight >= 700 else 1.02) + spacing * len(s)


def _wrap(s: str, size: float, width: float, weight: int):
    """Fewest lines, then the most balanced split; None if a word is too wide."""
    words = s.split()
    if not words or any(text_width(w, size, weight) > width for w in words):
        return None
    best: dict[int, tuple] = {len(words): (0, 0.0, [])}
    for i in range(len(words) - 1, -1, -1):
        options = []
        for j in range(i + 1, len(words) + 1):
            line = " ".join(words[i:j])
            w = text_width(line, size, weight)
            if w > width:
                break
            rest = best[j]
            slack = (width - w) ** 2 * (0.25 if j == len(words) else 1.0)
            options.append((rest[0] + 1, rest[1] + slack, [line] + rest[2]))
        best[i] = min(options, key=lambda o: (o[0], o[1]))
    return best[0][2]


def fit(s: str, width: float, max_lines: int, hi: float, lo: float = 13,
        weight: int = 700):
    """Largest size at which s fits width in max_lines -- never cropped.

    If even ``lo`` is too big (a very long future name), it keeps shrinking
    and then allows more lines rather than dropping a word.
    """
    size = hi
    while size >= 10:
        lines = _wrap(s, size, width, weight)
        if lines is not None and len(lines) <= max_lines:
            return size, lines
        size -= 1 if size > lo else 0.5
    return 10, _wrap(s, 10, width, weight) or [s]


def txt(x, y, s, size, fill=NAVY, weight=700, anchor="middle", spacing=0,
        opacity=None) -> str:
    extra = f' letter-spacing="{spacing}"' if spacing else ""
    extra += f' opacity="{opacity}"' if opacity else ""
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size:g}"'
            f' font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"'
            f'{extra}>{escape(str(s))}</text>')


def display_form(form: str) -> str:
    form = str(form or "").strip()
    return form[:1].upper() + form[1:] if form else "Pack"


def secondary(item: dict) -> str:
    """Composition as printed on the pack: full for one salt, every salt
    (without strengths) for a combination, nothing invented otherwise."""
    comp = item.get("composition") or []
    if len(comp) == 1:
        salt, strength = comp[0]["salt"], str(comp[0].get("strength", "")).strip()
        return salt if strength.lower() in ("", "as per label") else f"{salt} {strength}"
    if comp:
        return " + ".join(c["salt"] for c in comp)
    return ""


def pill(item: dict, pal: Palette, cx: float, y: float, max_width: float,
         anchor="middle") -> str:
    """Form + pack size, e.g. 'Tablet · 15 tablets', shrunk to fit."""
    s = display_form(item.get("dosage_form", ""))
    if item.get("pack_size"):
        s += f" · {item['pack_size']}"
    size = 16.0
    while size > 10 and text_width(s, size) + 30 > max_width:
        size -= 0.5
    w = min(max_width, text_width(s, size) + 32)
    x = cx - w / 2 if anchor == "middle" else cx
    return (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="32" rx="16"'
            f' fill="{pal.light}"/>'
            + txt(x + w / 2, y + 21.5, s, size, pal.deep))


def label(item: dict, pal: Palette, cx: float, top: float, width: float, *,
          max_lines: int = 3, max_size: float = 44, category: bool = True,
          pill_y: float | None = None, show_pill: bool = True,
          comp_lines: int = 4, budget: float | None = None) -> tuple[str, float]:
    """Category eyebrow, rule, name and composition.

    ``budget`` is the height the shape can give the text: the name shrinks
    until the whole block fits it, so a long name can never run into the
    glyph or the form/pack pill below it. Returns (svg, bottom y).
    """
    cat = str(item.get("category") or "").upper()
    if item.get("blocked"):
        cat = "MEDICINE"
    cat_h = 30 if (category and cat) else 0
    comp = secondary(item)
    csize, clines = (fit(comp, width, comp_lines, 18, 13, weight=400)
                     if comp else (0, []))
    comp_h = 12 + len(clines) * csize * 1.3 if clines else 0
    size, lines = fit(str(item["name"]), width, max_lines, max_size)
    while budget is not None and size > 15 and \
            cat_h + len(lines) * size * 1.08 + comp_h > budget:
        size, lines = fit(str(item["name"]), width, max_lines, size - 2)
    out, y = [], top
    if cat_h:
        esize = 12.5
        while esize > 8 and text_width(cat, esize, 700, 2.2) > width - 52:
            esize -= 0.5
        out.append(txt(cx, y, cat, esize, pal.deep, 700, spacing=2.2))
        y += 14
        out.append(f'<rect x="{cx - 19:g}" y="{y:g}" width="38" height="4"'
                   f' rx="2" fill="{pal.accent}"/>')
        y += 16
    for line in lines:
        y += size * 0.92
        out.append(txt(cx, y, line, size, NAVY))
        y += size * 0.16
    if clines:
        y += 12
        for line in clines:
            y += csize * 0.95
            out.append(txt(cx, y, line, csize, GREY, 400))
            y += csize * 0.35
    if show_pill:
        out.append(pill(item, pal, cx, pill_y if pill_y is not None else y + 14,
                        width + 24))
    return "".join(out), y


def motif(cx: float, top: float, bottom: float, pal: Palette,
          pharma: bool = True) -> str:
    """Quiet decoration in whatever space a short name leaves, or nothing."""
    if bottom - top < 66:
        return ""
    cy = (top + bottom) / 2
    if pharma:
        return (f'<circle cx="{cx:g}" cy="{cy:g}" r="{min(62, (bottom - top) / 2 - 4):g}"'
                f' fill="{pal.tint}"/>' + molecule(cx, cy, pal, .9))
    return (f'<circle cx="{cx - 34:g}" cy="{cy + 8:g}" r="34" fill="{pal.light}"/>'
            f'<circle cx="{cx + 26:g}" cy="{cy - 10:g}" r="26" fill="none"'
            f' stroke="{pal.mid}" stroke-width="4"/>'
            f'<circle cx="{cx + 58:g}" cy="{cy + 22:g}" r="9" fill="{pal.accent}"/>'
            f'<path d="M{cx - 78:g} {cy + 34:g}C{cx - 34:g} {cy + 6:g} '
            f'{cx + 20:g} {cy + 52:g} {cx + 78:g} {cy + 18:g}" fill="none"'
            f' stroke="{pal.mid}" stroke-width="4" stroke-linecap="round"/>')

def cross_mark(x: float, y: float, pal: Palette, s: float = 30) -> str:
    """Generic pharmacy cross in a rounded square -- not anyone's logo."""
    c, a, b = s / 2, s * 0.16, s * 0.34
    return (f'<rect x="{x:g}" y="{y:g}" width="{s:g}" height="{s:g}" rx="{s * 0.3:g}"'
            f' fill="{pal.accent}"/>'
            f'<path d="M{x + c - a:g} {y + c - b:g}h{2 * a:g}v{b - a:g}h{b - a:g}'
            f'v{2 * a:g}h{a - b:g}v{b - a:g}h{-2 * a:g}v{a - b:g}h{a - b:g}'
            f'v{-2 * a:g}h{b - a:g}Z" fill="#fff"/>')


def rx_badge(item: dict) -> str:
    if not item.get("prescription_required"):
        return ""
    return ('<g><rect x="492" y="44" width="58" height="34" rx="17" fill="#fff"'
            ' stroke="#d8e2e0"/><text x="521" y="67" font-family="' + FONT + '"'
            ' font-size="18" font-weight="700" fill="#b03a3a"'
            ' text-anchor="middle">Rx</text></g>')


def molecule(cx: float, cy: float, pal: Palette, scale: float = 1.0) -> str:
    """Quiet pharma motif: linked dots, no claim implied."""
    dots = [(-58, 10, 7), (-22, -16, 10), (18, 6, 7), (52, -14, 9), (34, 30, 6)]
    pts = [(cx + x * scale, cy + y * scale, r * scale) for x, y, r in dots]
    links = "".join(
        f'<line x1="{pts[a][0]:g}" y1="{pts[a][1]:g}" x2="{pts[b][0]:g}"'
        f' y2="{pts[b][1]:g}" stroke="{pal.mid}" stroke-width="2.5"/>'
        for a, b in ((0, 1), (1, 2), (2, 3), (2, 4)))
    circles = "".join(
        f'<circle cx="{x:g}" cy="{y:g}" r="{r:g}" fill="{pal.light}"'
        f' stroke="{pal.accent}" stroke-width="2.5"/>' for x, y, r in pts)
    return links + circles


# ------------------------------------------------------------------- pack parts
def carton(x, y, w, h, pal: Palette, depth=36, dy=-26, wave=True,
           clip="cf") -> str:
    """Three-quarter carton: white front, tinted top, deep accent side."""
    side = (f'<polygon points="{x + w:g},{y:g} {x + w + depth:g},{y + dy:g} '
            f'{x + w + depth:g},{y + h + dy:g} {x + w:g},{y + h:g}"'
            f' fill="url(#deep)"/>')
    top = (f'<polygon points="{x:g},{y:g} {x + depth:g},{y + dy:g} '
           f'{x + w + depth:g},{y + dy:g} {x + w:g},{y:g}" fill="{pal.light}"/>'
           f'<line x1="{x + depth * 0.5:g}" y1="{y + dy * 0.5:g}"'
           f' x2="{x + w + depth * 0.5:g}" y2="{y + dy * 0.5:g}"'
           f' stroke="{pal.mid}" stroke-width="2"/>')
    # Side panel detail: a few quiet rules, never fake small print.
    rules = "".join(
        f'<line x1="{x + w + 7:g}" y1="{y + 60 + i * 18:g}"'
        f' x2="{x + w + depth - 6:g}" y2="{y + 60 + i * 18 + dy * 0.72:g}"'
        f' stroke="#ffffff" stroke-opacity=".45" stroke-width="3"'
        f' stroke-linecap="round"/>' for i in range(4))
    front = (f'<clipPath id="{clip}"><rect x="{x:g}" y="{y:g}" width="{w:g}"'
             f' height="{h:g}" rx="7"/></clipPath>'
             f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"'
             f' fill="url(#face)"/>')
    if wave:
        front += (
            f'<g clip-path="url(#{clip})">'
            f'<path d="M{x:g} {y + h - 46:g}C{x + w * 0.3:g} {y + h - 84:g} '
            f'{x + w * 0.55:g} {y + h - 8:g} {x + w:g} {y + h - 52:g}'
            f'V{y + h:g}H{x:g}Z" fill="{pal.light}"/>'
            f'<path d="M{x:g} {y + h - 46:g}C{x + w * 0.3:g} {y + h - 84:g} '
            f'{x + w * 0.55:g} {y + h - 8:g} {x + w:g} {y + h - 52:g}"'
            f' fill="none" stroke="{pal.accent}" stroke-width="3"/>'
            f'<rect x="{x:g}" y="{y:g}" width="9" height="{h:g}"'
            f' fill="{pal.accent}"/></g>')
    front += (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"'
              f' fill="none" stroke="#d5deda" stroke-width="1.5"/>')
    return side + top + rules + front


def _tablet(cx, cy, r, pal) -> str:
    return (f'<circle cx="{cx:g}" cy="{cy + 2:g}" r="{r:g}" fill="#b9c4c9"/>'
            f'<circle cx="{cx:g}" cy="{cy:g}" r="{r:g}" fill="#fdfefe"'
            f' stroke="#cdd7da"/>'
            f'<line x1="{cx - r * 0.72:g}" y1="{cy:g}" x2="{cx + r * 0.72:g}"'
            f' y2="{cy:g}" stroke="#d3dde0" stroke-width="2.5"/>')


def _capsule(cx, cy, pal, angle=-28, s=1.0) -> str:
    w, h = 27 * s, 10.5 * s
    return (f'<g transform="translate({cx:g} {cy:g}) rotate({angle:g})">'
            f'<rect x="{-w:g}" y="{-h + 2:g}" width="{2 * w:g}" height="{2 * h:g}"'
            f' rx="{h:g}" fill="#b9c4c9"/>'
            f'<rect x="{-w:g}" y="{-h:g}" width="{2 * w:g}" height="{2 * h:g}"'
            f' rx="{h:g}" fill="{pal.accent}"/>'
            f'<path d="M0 {-h:g}H{w - h:g}A{h:g} {h:g} 0 0 1 {w - h:g} {h:g}H0Z"'
            f' fill="#fdfefe"/>'
            f'<rect x="{-w + 6 * s:g}" y="{-h + 3.5 * s:g}" width="{30 * s:g}"'
            f' height="{4 * s:g}" rx="2" fill="#fff" opacity=".55"/></g>')


def blister(x, y, w, h, pal: Palette, capsule=False, angle=6, rows=5) -> str:
    unit = ('<rect x="-26" y="-22" width="52" height="44" rx="12" fill="#e7edef"'
            ' stroke="#c6d0d4"/>'
            + (_capsule(0, 0, pal, -26, .82) if capsule else _tablet(0, 0, 16, pal)))
    cells = "".join(
        f'<use href="#cell" transform="translate({x + w * (0.28 + 0.44 * c):g} '
        f'{y + h * (r + 0.5) / rows:g})"/>'
        for r in range(rows) for c in range(2))
    return (f'<defs><g id="cell">{unit}</g></defs>'
            f'<g transform="rotate({angle:g} {x + w / 2:g} {y + h / 2:g})">'
            f'<rect x="{x:g}" y="{y + 6:g}" width="{w:g}" height="{h:g}" rx="16"'
            f' fill="#9fb0b6" opacity=".55"/>'
            f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="16"'
            f' fill="url(#foil)" stroke="#b7c3c8"/>'
            + cells
            + f'<polygon points="{x + 14:g},{y + h:g} {x + w * 0.55:g},{y:g} '
              f'{x + w * 0.78:g},{y:g} {x + 44:g},{y + h:g}" fill="#fff"'
              f' opacity=".28"/></g>')


def glyph(kind: str, cx: float, cy: float, pal: Palette, scale: float = 1.0) -> str:
    """Simple original line glyph for devices and non-drug packs."""
    a, d, l, m = pal.accent, pal.deep, pal.light, pal.mid
    s = f'stroke="{d}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"'
    g = {
        "thermometer":
            f'<g transform="rotate(38 {cx:g} {cy:g})"><rect x="{cx - 17:g}" y="{cy - 78:g}" width="34" height="138" rx="17" fill="#fff" {s}/>'
            f'<rect x="{cx - 10:g}" y="{cy - 58:g}" width="20" height="42" rx="5" fill="{l}"/>'
            f'<circle cx="{cx:g}" cy="{cy + 18:g}" r="7" fill="{a}"/>'
            f'<path d="M{cx - 6:g} {cy + 60:g}h12l-3 26h-6Z" fill="{m}"/></g>',
        "bp":
            f'<rect x="{cx - 78:g}" y="{cy - 62:g}" width="118" height="126" rx="18" fill="#fff" {s}/>'
            f'<rect x="{cx - 62:g}" y="{cy - 46:g}" width="86" height="58" rx="8" fill="{l}"/>'
            f'<path d="M{cx - 52:g} {cy - 17:g}h18l7-15 10 28 7-13h24" fill="none" stroke="{a}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="{cx - 19:g}" cy="{cy + 38:g}" r="13" fill="{a}"/>'
            f'<path d="M{cx + 40:g} {cy + 30:g}C{cx + 78:g} {cy + 34:g} {cx + 70:g} {cy - 18:g} {cx + 88:g} {cy - 30:g}" fill="none" {s}/>'
            f'<rect x="{cx + 62:g}" y="{cy - 66:g}" width="42" height="62" rx="12" fill="{m}" transform="rotate(14 {cx + 83:g} {cy - 35:g})"/>',
        "oximeter":
            f'<path d="M{cx - 62:g} {cy + 48:g}V{cy - 18:g}c0-30 26-52 62-52s62 22 62 52v66c0 12-10 20-22 20H{cx - 40:g}c-12 0-22-8-22-20Z" fill="#fff" {s}/>'
            f'<rect x="{cx - 38:g}" y="{cy - 52:g}" width="76" height="46" rx="9" fill="{NAVY}"/>'
            f'<path d="M{cx - 28:g} {cy - 29:g}h14l6-12 9 22 6-10h21" fill="none" stroke="#39e3b4" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M{cx - 62:g} {cy + 22:g}c34 14 90 14 124 0" fill="none" {s}/>'
            f'<circle cx="{cx:g}" cy="{cy + 46:g}" r="9" fill="{a}"/>',
        "glucometer":
            f'<rect x="{cx - 42:g}" y="{cy - 52:g}" width="84" height="128" rx="22" fill="#fff" {s}/>'
            f'<rect x="{cx - 27:g}" y="{cy - 32:g}" width="54" height="44" rx="7" fill="{l}"/>'
            f'<circle cx="{cx:g}" cy="{cy + 42:g}" r="13" fill="{a}"/>'
            f'<rect x="{cx - 8:g}" y="{cy - 92:g}" width="16" height="46" rx="4" fill="{m}"/>'
            f'<rect x="{cx - 8:g}" y="{cy - 92:g}" width="16" height="13" fill="{a}"/>',
        "nebuliser":
            f'<rect x="{cx - 86:g}" y="{cy - 6:g}" width="132" height="74" rx="18" fill="#fff" {s}/>'
            f'<rect x="{cx - 66:g}" y="{cy + 12:g}" width="52" height="14" rx="7" fill="{l}"/>'
            f'<circle cx="{cx + 18:g}" cy="{cy + 34:g}" r="12" fill="{a}"/>'
            f'<path d="M{cx - 62:g} {cy - 6:g}c4-24 70-24 76 0" fill="none" {s}/>'
            f'<path d="M{cx + 46:g} {cy + 20:g}C{cx + 86:g} {cy + 12:g} {cx + 58:g} {cy - 34:g} {cx + 76:g} {cy - 52:g}" fill="none" stroke="{m}" stroke-width="6" stroke-linecap="round"/>'
            f'<path d="M{cx + 48:g} {cy - 82:g}c22-8 48 2 52 20 3 16-12 30-30 30s-30-12-28-28c1-10 2-16 6-22Z" fill="{l}" {s}/>',
        "strips":
            f'<rect x="{cx - 66:g}" y="{cy - 34:g}" width="76" height="104" rx="14" fill="#fff" {s}/>'
            f'<rect x="{cx - 70:g}" y="{cy - 58:g}" width="84" height="28" rx="9" fill="{a}"/>'
            f'<rect x="{cx - 52:g}" y="{cy - 6:g}" width="48" height="46" rx="7" fill="{l}"/>'
            + "".join(f'<g transform="rotate({-18 + i * 16} {cx + 46:g} {cy + 60:g})"><rect x="{cx + 38:g}" y="{cy - 66:g}" width="16" height="126" rx="5" fill="#fff" stroke="{m}" stroke-width="3"/><rect x="{cx + 38:g}" y="{cy - 66:g}" width="16" height="18" fill="{a}"/></g>' for i in range(3)),
        "lancets":
            "".join(f'<g transform="translate({cx - 52 + i * 52:g} {cy:g}) rotate({-12 + i * 12})"><rect x="-11" y="-62" width="22" height="92" rx="10" fill="{a if i == 1 else m}"/><path d="M-7 30h14l-7 38Z" fill="#fff" {s}/></g>' for i in range(3)),
        "testkit":
            f'<g transform="rotate(-16 {cx:g} {cy:g})"><rect x="{cx - 96:g}" y="{cy - 27:g}" width="192" height="54" rx="27" fill="#fff" {s}/>'
            f'<rect x="{cx - 28:g}" y="{cy - 15:g}" width="66" height="30" rx="8" fill="{l}"/>'
            f'<circle cx="{cx - 66:g}" cy="{cy:g}" r="11" fill="{l}" stroke="{m}" stroke-width="3"/>'
            f'<rect x="{cx + 58:g}" y="{cy - 27:g}" width="16" height="54" fill="{a}"/></g>',
        "plaster":
            f'<g transform="rotate(-18 {cx:g} {cy:g})"><rect x="{cx - 102:g}" y="{cy - 30:g}" width="204" height="60" rx="30" fill="#f0c9a8" {s}/>'
            f'<rect x="{cx - 34:g}" y="{cy - 30:g}" width="68" height="60" fill="#fff7ec"/>'
            + "".join(f'<circle cx="{cx + dx:g}" cy="{cy + dy:g}" r="3.5" fill="#d8a97e"/>' for dx in (-82, -62, 62, 82) for dy in (-13, 13))
            + f'</g><g transform="rotate(24 {cx:g} {cy + 44:g})"><rect x="{cx - 76:g}" y="{cy + 24:g}" width="152" height="42" rx="21" fill="#f4d6bc" stroke="{d}" stroke-width="4"/><rect x="{cx - 24:g}" y="{cy + 24:g}" width="48" height="42" fill="#fff7ec"/></g>',
        "roll":
            f'<ellipse cx="{cx - 34:g}" cy="{cy:g}" rx="56" ry="66" fill="#fff" {s}/>'
            f'<ellipse cx="{cx - 34:g}" cy="{cy:g}" rx="36" ry="44" fill="none" stroke="{m}" stroke-width="5"/>'
            f'<ellipse cx="{cx - 34:g}" cy="{cy:g}" rx="16" ry="21" fill="{l}" stroke="{m}" stroke-width="4"/>'
            f'<path d="M{cx + 16:g} {cy + 44:g}C{cx + 58:g} {cy + 66:g} {cx + 82:g} {cy + 40:g} {cx + 104:g} {cy + 52:g}v26C{cx + 70:g} {cy + 66:g} {cx + 44:g} {cy + 88:g} {cx + 8:g} {cy + 66:g}" fill="{l}" {s}/>',
        "gauze":
            "".join(f'<rect x="{cx - 74 + i * 13:g}" y="{cy - 58 + i * 15:g}" width="132" height="104" rx="10" fill="{"#fff" if i == 2 else l}" stroke="{m}" stroke-width="4"/>' for i in range(3))
            + "".join(f'<line x1="{cx - 36 + i * 22:g}" y1="{cy - 24:g}" x2="{cx - 36 + i * 22:g}" y2="{cy + 72:g}" stroke="{l}" stroke-width="4"/>' for i in range(6))
            + "".join(f'<line x1="{cx - 44:g}" y1="{cy - 12 + i * 20:g}" x2="{cx + 80:g}" y2="{cy - 12 + i * 20:g}" stroke="{l}" stroke-width="4"/>' for i in range(5)),
        "cotton":
            "".join(f'<circle cx="{cx + dx:g}" cy="{cy + dy:g}" r="{r:g}" fill="#fff" stroke="{m}" stroke-width="4"/>' for dx, dy, r in ((-62, 22, 38), (-24, -18, 46), (26, -26, 42), (64, 14, 36), (6, 28, 44)))
            + f'<path d="M{cx - 46:g} {cy + 18:g}c18-14 34 8 52-4s30-6 46 4" fill="none" stroke="{l}" stroke-width="6" stroke-linecap="round"/>',
        "buds":
            f'<path d="M{cx - 58:g} {cy + 74:g}l8-96h100l8 96Z" fill="{l}" {s}/>'
            + "".join(f'<g transform="rotate({-20 + i * 10} {cx:g} {cy + 30:g})"><line x1="{cx - 36 + i * 18:g}" y1="{cy + 40:g}" x2="{cx - 36 + i * 18:g}" y2="{cy - 66:g}" stroke="{m}" stroke-width="5" stroke-linecap="round"/><ellipse cx="{cx - 36 + i * 18:g}" cy="{cy - 76:g}" rx="9" ry="15" fill="#fff" stroke="{m}" stroke-width="3"/></g>' for i in range(5)),
        "swabs":
            "".join(f'<g transform="rotate({-14 + i * 14} {cx:g} {cy + 50:g})"><rect x="{cx - 46 + i * 8:g}" y="{cy - 72:g}" width="92" height="132" rx="10" fill="{"#fff" if i == 1 else l}" stroke="{m}" stroke-width="4"/><rect x="{cx - 46 + i * 8:g}" y="{cy - 72:g}" width="92" height="18" fill="{a}"/></g>' for i in range(3)),
        "gloves":
            f'<path d="M{cx - 38:g} {cy + 76:g}V{cy - 2:g}c-24-8-34-28-26-42 7-12 24-8 32 4V{cy - 58:g}c0-10 16-10 16 0v-14c0-11 17-11 17 0v-6c0-11 17-11 17 0v10c0-10 16-9 16 1v66c0 24-12 38-12 79Z" fill="{l}" {s}/>'
            f'<rect x="{cx - 42:g}" y="{cy + 62:g}" width="88" height="16" rx="7" fill="{a}"/>',
        "mask":
            f'<path d="M{cx - 66:g} {cy - 34:g}C{cx - 112:g} {cy - 52:g} {cx - 112:g} {cy + 46:g} {cx - 66:g} {cy + 34:g}M{cx + 66:g} {cy - 34:g}C{cx + 112:g} {cy - 52:g} {cx + 112:g} {cy + 46:g} {cx + 66:g} {cy + 34:g}" fill="none" stroke="{m}" stroke-width="5"/>'
            f'<path d="M{cx - 70:g} {cy - 48:g}c46-14 94-14 140 0v72c0 30-30 48-70 48s-70-18-70-48Z" fill="{l}" {s}/>'
            + "".join(f'<path d="M{cx - 58:g} {cy - 18 + i * 26:g}c38 12 78 12 116 0" fill="none" stroke="{m}" stroke-width="5" stroke-linecap="round"/>' for i in range(3)),
        "support":
            f'<path d="M{cx - 58:g} {cy - 76:g}h116l-14 152H{cx - 44:g}Z" fill="{NAVY}"/>'
            f'<path d="M{cx - 58:g} {cy - 76:g}h116l-4 42H{cx - 54:g}Z" fill="{a}"/>'
            f'<ellipse cx="{cx:g}" cy="{cy + 8:g}" rx="30" ry="38" fill="none" stroke="{m}" stroke-width="6"/>'
            + "".join(f'<line x1="{cx - 48:g}" y1="{cy + 52 + i * 11:g}" x2="{cx + 48:g}" y2="{cy + 52 + i * 11:g}" stroke="{m}" stroke-width="4"/>' for i in range(2)),
        "gelpack":
            f'<rect x="{cx - 92:g}" y="{cy - 62:g}" width="184" height="124" rx="28" fill="{l}" {s}/>'
            f'<rect x="{cx - 74:g}" y="{cy - 44:g}" width="148" height="88" rx="20" fill="{m}" opacity=".65"/>'
            + "".join(f'<circle cx="{cx + dx:g}" cy="{cy + dy:g}" r="6" fill="#fff" opacity=".8"/>' for dx, dy in ((-48, -18), (-8, 12), (34, -24), (56, 18), (-34, 28))),
        "hotwater":
            f'<path d="M{cx - 18:g} {cy - 52:g}c-34 8-52 30-52 62v34c0 22 16 34 38 34h64c22 0 38-12 38-34V{cy + 10:g}c0-32-18-54-52-62Z" fill="{a}"/>'
            f'<rect x="{cx - 20:g}" y="{cy - 76:g}" width="40" height="30" rx="8" fill="{NAVY}"/>'
            + "".join(f'<line x1="{cx - 44 + i * 22:g}" y1="{cy - 18:g}" x2="{cx - 44 + i * 22:g}" y2="{cy + 58:g}" stroke="#fff" stroke-opacity=".45" stroke-width="6" stroke-linecap="round"/>' for i in range(5)),
        "triangle":
            f'<path d="M{cx:g} {cy - 74:g}L{cx + 98:g} {cy + 66:g}H{cx - 98:g}Z" fill="#fff" {s}/>'
            f'<path d="M{cx:g} {cy - 74:g}L{cx + 30:g} {cy + 66:g}M{cx:g} {cy - 74:g}L{cx - 42:g} {cy + 66:g}" stroke="{l}" stroke-width="7"/>',
        "foils":
            "".join(f'<g transform="rotate({-16 + i * 16} {cx:g} {cy + 46:g})"><rect x="{cx - 52:g}" y="{cy - 70:g}" width="104" height="104" rx="14" fill="{a if i == 1 else m}"/><circle cx="{cx:g}" cy="{cy - 18:g}" r="34" fill="none" stroke="#fff" stroke-opacity=".75" stroke-width="5"/></g>' for i in range(3)),
        "tampons":
            "".join(f'<g transform="translate({cx - 54 + i * 54:g} {cy:g}) rotate({-8 + i * 8})"><rect x="-17" y="-72" width="34" height="128" rx="17" fill="#fff" stroke="{m}" stroke-width="4"/><rect x="-17" y="-72" width="34" height="26" rx="13" fill="{a if i == 1 else m}"/><path d="M0 56c0 16 12 18 10 32" fill="none" stroke="{m}" stroke-width="4"/></g>' for i in range(3)),
        "cup":
            f'<path d="M{cx - 56:g} {cy - 62:g}c0 66 20 104 56 118 36-14 56-52 56-118Z" fill="{m}"/>'
            f'<ellipse cx="{cx:g}" cy="{cy - 62:g}" rx="56" ry="15" fill="{l}" {s}/>'
            f'<rect x="{cx - 6:g}" y="{cy + 54:g}" width="12" height="34" rx="6" fill="{a}"/>'
            f'<path d="M{cx - 38:g} {cy - 34:g}c4 42 14 68 30 82" fill="none" stroke="#fff" stroke-opacity=".65" stroke-width="7" stroke-linecap="round"/>',
        "toothbrush":
            f'<g transform="rotate(24 {cx:g} {cy:g})"><path d="M{cx - 10:g} {cy + 96:g}c-8-60-4-104 4-142l6-34h18c8 0 12 6 11 14l-8 52c-4 34-2 70 3 110 1 12-32 12-34 0Z" fill="{a}"/>'
            + "".join(f'<rect x="{cx + 2 + (i % 3) * 8:g}" y="{cy - 104 + (i // 3) * 13:g}" width="6" height="9" rx="3" fill="#fff"/>' for i in range(12))
            + f'<rect x="{cx - 5:g}" y="{cy + 26:g}" width="13" height="52" rx="6" fill="#fff" opacity=".55"/></g>',
        "razor":
            "".join(f'<g transform="translate({cx - 46 + i * 92:g} {cy:g}) rotate({-10 + i * 20})"><rect x="-44" y="-86" width="88" height="34" rx="12" fill="{NAVY}"/><rect x="-36" y="-78" width="72" height="7" rx="3" fill="{m}"/><path d="M-8 -52h16l6 128c1 14-29 14-28 0Z" fill="{a if i else m}"/></g>' for i in range(2)),
        "nailcutter":
            f'<g transform="rotate(-28 {cx:g} {cy:g})"><path d="M{cx - 58:g} {cy - 16:g}h92c26 0 40 12 40 26s-14 26-40 26h-92Z" fill="url(#foil)" {s}/>'
            f'<path d="M{cx - 70:g} {cy - 44:g}C{cx - 10:g} {cy - 62:g} {cx + 48:g} {cy - 46:g} {cx + 70:g} {cy - 18:g}l-18 8C{cx + 20:g} {cy - 34:g} {cx - 30:g} {cy - 30:g} {cx - 62:g} {cy - 18:g}Z" fill="{m}"/>'
            f'<circle cx="{cx + 58:g}" cy="{cy + 8:g}" r="10" fill="{d}"/></g>',
        "comb":
            f'<g transform="rotate(-12 {cx:g} {cy:g})"><rect x="{cx - 104:g}" y="{cy - 58:g}" width="208" height="30" rx="15" fill="{a}"/>'
            + "".join(f'<rect x="{cx - 96 + i * 15:g}" y="{cy - 30:g}" width="7" height="{86 if i < 7 else 64}" rx="3" fill="{d}"/>' for i in range(14))
            + "</g>",
        "tongue":
            f'<path d="M{cx - 78:g} {cy + 78:g}C{cx - 86:g} {cy - 30:g} {cx - 44:g} {cy - 78:g} {cx:g} {cy - 78:g}s86 48 78 156" fill="none" stroke="{a}" stroke-width="13" stroke-linecap="round"/>'
            f'<circle cx="{cx - 78:g}" cy="{cy + 78:g}" r="13" fill="{d}"/><circle cx="{cx + 78:g}" cy="{cy + 78:g}" r="13" fill="{d}"/>',
        "floss":
            f'<rect x="{cx - 58:g}" y="{cy - 20:g}" width="116" height="96" rx="20" fill="#fff" {s}/>'
            f'<path d="M{cx - 58:g} {cy - 20:g}c0-34 26-54 58-54s58 20 58 54Z" fill="{a}"/>'
            f'<circle cx="{cx:g}" cy="{cy + 30:g}" r="27" fill="{l}"/>'
            f'<path d="M{cx + 24:g} {cy - 62:g}C{cx + 74:g} {cy - 96:g} {cx + 104:g} {cy - 60:g} {cx + 88:g} {cy - 24:g}" fill="none" stroke="{m}" stroke-width="4"/>',
        "pad":
            f'<path d="M{cx - 34:g} {cy - 82:g}h68c10 34 10 52 4 70l44 14c10 4 10 22 0 26l-44 12c6 20 4 38-4 62h-68c-8-24-10-42-4-62l-44-12c-10-4-10-22 0-26l44-14c-6-18-6-36 4-70Z" fill="#fff" {s}/>'
            f'<rect x="{cx - 19:g}" y="{cy - 64:g}" width="38" height="150" rx="19" fill="{l}"/>',
        "diaper":
            f'<path d="M{cx - 92:g} {cy - 58:g}h184l-18 44c-26 6-38 22-44 48-4 20-16 30-30 30s-26-10-30-30c-6-26-18-42-44-48Z" fill="#fff" {s}/>'
            f'<rect x="{cx - 92:g}" y="{cy - 58:g}" width="184" height="26" rx="10" fill="{m}"/>'
            f'<rect x="{cx - 34:g}" y="{cy - 18:g}" width="68" height="66" rx="18" fill="{l}"/>'
            f'<rect x="{cx - 92:g}" y="{cy - 24:g}" width="34" height="20" rx="8" fill="{a}"/><rect x="{cx + 58:g}" y="{cy - 24:g}" width="34" height="20" rx="8" fill="{a}"/>',
        "sheet":
            f'<path d="M{cx - 70:g} {cy + 72:g}C{cx - 88:g} {cy + 10:g} {cx - 40:g} {cy - 6:g} {cx - 52:g} {cy - 58:g}c30 18 44 4 62-16 8 26 30 30 52 20-8 34 16 48 10 82-5 30-24 44-52 44Z" fill="#fff" {s}/>'
            f'<path d="M{cx - 38:g} {cy - 30:g}c22 26 8 52 30 76M{cx + 28:g} {cy - 42:g}c-6 34 20 48 12 84" fill="none" stroke="{l}" stroke-width="7"/>',
        "circles":
            "".join(f'<circle cx="{cx + dx:g}" cy="{cy + dy:g}" r="44" fill="#fff" stroke="{m}" stroke-width="4"/><circle cx="{cx + dx:g}" cy="{cy + dy:g}" r="31" fill="none" stroke="{l}" stroke-width="6"/>' for dx, dy in ((-52, 18), (6, -26), (58, 26))),
        "brief":
            f'<path d="M{cx - 88:g} {cy - 54:g}h176l-10 58c-30 4-46 24-54 58H{cx - 24:g}c-8-34-24-54-54-58Z" fill="{NAVY}"/>'
            f'<rect x="{cx - 88:g}" y="{cy - 54:g}" width="176" height="20" rx="9" fill="{a}"/>',
        "cross": cross_mark(cx - 38, cy - 38, pal, 76),
    }
    body = g.get(kind, g["cross"])
    if scale == 1.0:
        return body
    return (f'<g transform="translate({cx:g} {cy:g}) scale({scale:g})'
            f' translate({-cx:g} {-cy:g})">{body}</g>')


def glyph_kind_for(item: dict) -> str:
    text = f"{item.get('name', '')} {item.get('dosage_form', '')}".lower()
    rules = (
        (("thermometer",), "thermometer"), (("blood pressure",), "bp"),
        (("oximeter",), "oximeter"), (("glucometer",), "glucometer"),
        (("nebuliser", "nebulizer"), "nebuliser"),
        (("test strips",), "strips"), (("lancet",), "lancets"),
        (("pregnancy", "test kit"), "testkit"),
        (("triangular",), "triangle"),
        (("plaster", "adhesive bandage"), "plaster"),
        (("crepe", "roller", "tape"), "roll"), (("gauze",), "gauze"),
        (("cotton buds",), "buds"), (("cotton pads", "breast pads"), "circles"),
        (("cotton",), "cotton"), (("swab",), "swabs"),
        (("glove",), "gloves"), (("mask",), "mask"),
        (("support",), "support"), (("gel pack",), "gelpack"),
        (("hot water",), "hotwater"), (("condom",), "foils"),
        (("tampon",), "tampons"), (("menstrual cup",), "cup"),
        (("toothbrush",), "toothbrush"), (("razor",), "razor"),
        (("nail",), "nailcutter"), (("comb",), "comb"),
        (("tongue",), "tongue"), (("floss",), "floss"),
        (("diaper",), "diaper"), (("period panties",), "brief"),
        (("wipe", "tissue", "underpad"), "sheet"),
        (("pad", "napkin", "liner"), "pad"), (("bandage",), "roll"),
    )
    for words, kind in rules:
        if any(w in text for w in words):
            return kind
    return "cross"


# ---------------------------------------------------------------------- shapes

def tablet_pack(item, pal, capsule=False):
    out = [carton(94, 90, 304, 440, pal), cross_mark(120, 110, pal, 30)]
    text, bottom = label(item, pal, 250, 134, 242, max_lines=3, max_size=48,
                         show_pill=False, budget=226)
    out.append(text)
    out.append(motif(250, bottom + 12, 468, pal))
    out.append(pill(item, pal, 250, 478, 266))
    out.append(blister(392, 210, 124, 320, pal, capsule=capsule))
    return "".join(out)



def box_pack(item, pal, kind=None, x=110, y=84, w=344, h=446):
    out = [carton(x, y, w, h, pal), cross_mark(x + 26, y + 22, pal, 30)]
    cx = x + w / 2 + 4
    text, bottom = label(item, pal, cx, y + 48, w - 58, max_lines=3,
                         max_size=44, show_pill=False, budget=184)
    out.append(text)
    pill_y = y + h - 48
    cy = max(y + 268, min(y + 322, (bottom + pill_y) / 2 + 8))
    out.append(f'<circle cx="{cx:g}" cy="{cy:g}" r="90" fill="{pal.tint}"/>')
    out.append(glyph(kind or glyph_kind_for(item), cx, cy, pal, .92))
    out.append(pill(item, pal, cx, pill_y, w - 40))
    return "".join(out)


def _bottle_body(x, w, top, pal, fill, label_y, label_h, label_fill="#ffffff"):
    cx = x + w / 2
    return (
        f'<path d="M{x:g} {top + 52:g}C{x:g} {top + 8:g} {cx - 58:g} {top - 2:g} '
        f'{cx - 48:g} {top - 28:g}H{cx + 48:g}C{cx + 58:g} {top - 2:g} '
        f'{x + w:g} {top + 8:g} {x + w:g} {top + 52:g}V498c0 20-14 32-34 32'
        f'H{x + 34:g}c-20 0-34-12-34-32Z" fill="{fill}" stroke="#c3d2ce" stroke-width="1.5"/>'
        f'<rect x="{x:g}" y="{label_y:g}" width="{w:g}" height="{label_h:g}"'
        f' fill="{label_fill}"/>'
        f'<rect x="{x:g}" y="{label_y:g}" width="{w:g}" height="8"'
        f' fill="{pal.accent}"/>'
        f'<rect x="{x + 18:g}" y="{top + 34:g}" width="20" height="{484 - top:g}" rx="10"'
        f' fill="#fff" opacity=".20"/>'
        f'<rect x="{x + w - 30:g}" y="{top + 34:g}" width="12" height="{484 - top:g}"'
        f' rx="6" fill="{NAVY}" opacity=".07"/>')


def bottle(item, pal, variant="medicine"):
    if variant == "medicine":
        x, w, top, fill = 162, 276, 174, "url(#deep)"
    elif variant in ("oil", "talc"):
        x, w, top, fill = 188, 224, 180, "url(#face)"
    else:
        x, w, top, fill = 176, 248, 178, "url(#face)"
    cx, label_y, label_h = x + w / 2, 228, 252
    out = []
    if variant == "pump":
        out.append(
            f'<rect x="{cx - 15:g}" y="104" width="30" height="58" fill="{pal.mid}"/>'
            f'<path d="M{cx - 16:g} 82h92c12 0 18 7 18 16v10h-34c-8 0-12-4-14-10'
            f'H{cx - 16:g}Z" fill="{NAVY}"/>'
            f'<rect x="{cx - 42:g}" y="150" width="84" height="34" rx="8"'
            f' fill="{pal.accent}"/>')
        top = 196
    elif variant == "talc":
        out.append(f'<path d="M{cx - 72:g} 178c0-58 30-92 72-92s72 34 72 92Z"'
                   f' fill="{pal.accent}"/>'
                   f'<rect x="{cx - 72:g}" y="166" width="144" height="14"'
                   f' fill="{pal.deep}"/>')
        top = 196
    elif variant in ("flip", "cosmetic"):
        out.append(f'<rect x="{cx - 66:g}" y="96" width="132" height="76" rx="16"'
                   f' fill="{pal.accent}"/>'
                   f'<rect x="{cx - 66:g}" y="150" width="132" height="7"'
                   f' fill="{pal.deep}" opacity=".55"/>'
                   f'<rect x="{cx - 22:g}" y="112" width="44" height="9" rx="4"'
                   f' fill="#fff" opacity=".65"/>')
    elif variant == "mouthwash":
        out.append(f'<path d="M{cx - 58:g} 170l10-92c1-10 8-16 18-16h60c10 0 17 6 '
                   f'18 16l10 92Z" fill="{pal.accent}"/>'
                   f'<rect x="{cx - 58:g}" y="156" width="116" height="12"'
                   f' fill="{pal.deep}"/>')
    else:  # ribbed medicine / oil cap
        out.append(f'<rect x="{cx - 58:g}" y="68" width="116" height="72" rx="12"'
                   f' fill="{NAVY}"/>'
                   + "".join(f'<line x1="{cx - 44 + i * 14.5:g}" y1="78"'
                             f' x2="{cx - 44 + i * 14.5:g}" y2="130" stroke="#fff"'
                             f' stroke-opacity=".28" stroke-width="5"'
                             f' stroke-linecap="round"/>' for i in range(7))
                   + f'<rect x="{cx - 48:g}" y="138" width="96" height="20"'
                     f' fill="{pal.mid}"/>')
    out.append(_bottle_body(x, w, top, pal,
                            fill if variant == "medicine" else pal.light,
                            label_y, label_h))
    if variant != "medicine":
        out.append(f'<path d="M{x:g} 492C{x + w * 0.3:g} 452 {x + w * 0.58:g} 512 '
                   f'{x + w:g} 478V498c0 20-14 32-34 32H{x + 34:g}'
                   f'c-20 0-34-12-34-32Z" fill="{pal.light}"/>')
    text, bottom = label(item, pal, cx, label_y + 34, w - 38, max_lines=4,
                         max_size=43, show_pill=False, comp_lines=3, budget=168)
    out.append(text)
    out.append(motif(cx, bottom + 8, 430, pal, pharma=variant == "medicine"))
    out.append(pill(item, pal, cx, 438, w - 18))
    if variant == "medicine" and "suspension" in str(item.get("dosage_form")):
        out.append(f'<path d="M438 448h74l-9 66c-1 9-8 14-17 14h-22c-9 0-16-5-17-14Z"'
                   f' fill="#ffffff" fill-opacity=".82" stroke="{pal.mid}"'
                   f' stroke-width="4"/>'
                   + "".join(f'<line x1="452" y1="{472 + i * 14}" x2="472"'
                             f' y2="{472 + i * 14}" stroke="{pal.mid}"'
                             f' stroke-width="3.5"/>' for i in range(3)))
    return "".join(out)


def spray_can(item, pal, sleek=False):
    x, w = (196, 208) if sleek else (186, 228)
    cx = x + w / 2
    out = [
        f'<rect x="{x + 16:g}" y="58" width="{w - 32:g}" height="116" rx="22"'
        f' fill="url(#deep)"/>',
        f'<rect x="{x + 38:g}" y="74" width="18" height="82" rx="9" fill="#fff"'
        f' opacity=".25"/>',
        f'<path d="M{x + 12:g} 174c20-12 {w - 44:g}-12 {w - 24:g} 0l10 22H{x:g}Z"'
        f' fill="url(#foil)"/>',
        f'<path d="M{x:g} 194h{w:g}v300c0 20-14 36-36 36H{x + 36:g}'
        f'c-22 0-36-16-36-36Z" fill="url(#face)" stroke="#c3d2ce" stroke-width="1.5"/>',
        f'<path d="M{x:g} 494C{x + w * 0.3:g} 462 {x + w * 0.6:g} 518 {x + w:g} 486'
        f'v8c0 20-14 36-36 36H{x + 36:g}c-22 0-36-16-36-36Z" fill="{pal.light}"/>',
        f'<rect x="{x + 16:g}" y="204" width="17" height="296" rx="8" fill="#fff"'
        f' opacity=".7"/>',
    ]
    text, bottom = label(item, pal, cx, 238, w - 34, max_lines=4, max_size=42,
                         show_pill=False, comp_lines=3, budget=216)
    out.append(text)
    out.append(motif(cx, bottom + 8, 464, pal, pharma=not sleek))
    out.append(pill(item, pal, cx, 472, w - 14))
    return "".join(out)


def nasal_spray(item, pal):
    x, w, cx = 182, 236, 300
    out = [
        f'<path d="M282 132V70c0-12 8-20 18-20s18 8 18 20v62Z" fill="{NAVY}"/>',
        f'<circle cx="300" cy="66" r="7" fill="{pal.mid}"/>',
        f'<path d="M236 180c0-30 26-50 64-50s64 20 64 50Z" fill="{pal.accent}"/>',
        f'<rect x="250" y="174" width="100" height="36" rx="8" fill="{pal.deep}"/>',
        _bottle_body(x, w, 228, pal, "url(#face)", 268, 246, pal.tint),
    ]
    text, bottom = label(item, pal, cx, 302, w - 34, max_lines=4, max_size=38,
                         show_pill=False, comp_lines=2, budget=166)
    out.append(text)
    out.append(pill(item, pal, cx, 478, w - 16))
    return "".join(out)


def tube(item, pal):
    out = [
        f'<rect x="174" y="62" width="252" height="34" rx="6" fill="{pal.mid}"/>',
        "".join(f'<line x1="{188 + i * 15}" y1="66" x2="{188 + i * 15}" y2="92"'
                f' stroke="#fff" stroke-opacity=".65" stroke-width="4"/>'
                for i in range(16)),
        f'<path d="M168 96h264l-18 336c-1 16-12 28-28 28H214c-16 0-27-12-28-28Z"'
        f' fill="url(#face)" stroke="#c3d2ce" stroke-width="1.5"/>',
        f'<path d="M182 436C240 404 310 456 418 422l-4 10c-1 16-12 28-28 28H214'
        f'c-16 0-27-12-28-28Z" fill="{pal.light}"/>',
        f'<path d="M194 108l12 322c1 10 16 10 17 0l-8-322Z" fill="#fff" opacity=".75"/>',
        f'<rect x="224" y="456" width="152" height="76" rx="14" fill="url(#deep)"/>',
        f'<rect x="224" y="484" width="152" height="7" fill="#fff" opacity=".35"/>',
        f'<rect x="272" y="502" width="56" height="9" rx="4" fill="#fff" opacity=".55"/>',
    ]
    text, bottom = label(item, pal, 300, 144, 220, max_lines=5, max_size=44,
                         show_pill=False, comp_lines=3, budget=248)
    out.append(text)
    out.append(motif(300, bottom + 8, 398, pal,
                     pharma=bool(item.get("composition"))))
    out.append(pill(item, pal, 300, 406, 238))
    return "".join(out)


def jar(item, pal, tall=False):
    lid_y, body_y = (92, 168) if tall else (122, 196)
    out = [
        f'<rect x="156" y="{lid_y}" width="288" height="80" rx="20" fill="url(#deep)"/>',
        "".join(f'<line x1="{180 + i * 19}" y1="{lid_y + 13}" x2="{180 + i * 19}"'
                f' y2="{lid_y + 67}" stroke="#fff" stroke-opacity=".22"'
                f' stroke-width="6" stroke-linecap="round"/>' for i in range(13)),
        f'<path d="M144 {body_y}h312v{474 - body_y}c0 34-24 56-60 56H204'
        f'c-36 0-60-22-60-56Z" fill="url(#face)" stroke="#c3d2ce" stroke-width="1.5"/>',
        f'<path d="M144 488C220 454 310 514 456 478c0 32-24 52-60 52H204'
        f'c-36 0-60-20-60-42Z" fill="{pal.light}"/>',
        f'<rect x="170" y="{body_y + 18}" width="20" height="{452 - body_y}"'
        f' rx="10" fill="#fff" opacity=".8"/>',
    ]
    text, bottom = label(item, pal, 300, body_y + 56, 256, max_lines=3,
                         max_size=46, show_pill=False, comp_lines=3,
                         budget=452 - body_y - 56)
    out.append(text)
    out.append(motif(300, bottom + 8, 458, pal,
                     pharma=bool(item.get("composition"))))
    out.append(pill(item, pal, 300, 466, 272))
    return "".join(out)


def sachet(item, pal, behind=False):
    out = []
    if behind:
        out.append(f'<g transform="rotate(9 400 330)"><rect x="292" y="128"'
                   f' width="216" height="380" rx="18" fill="{pal.light}"/>'
                   f'<rect x="292" y="128" width="216" height="30" rx="14"'
                   f' fill="{pal.mid}"/></g>')
    x, w = (130, 296) if behind else (152, 296)
    cx = x + w / 2
    out += [
        f'<rect x="{x:g}" y="92" width="{w:g}" height="438" rx="20" fill="url(#face)"/>',
        f'<path d="M{x:g} 112c0-12 8-20 20-20h{w - 40:g}c12 0 20 8 20 20v14H{x:g}Z"'
        f' fill="{pal.accent}"/>',
        "".join(f'<line x1="{x + 18 + i * 18:g}" y1="98" x2="{x + 18 + i * 18:g}"'
                f' y2="122" stroke="#fff" stroke-opacity=".55" stroke-width="5"/>'
                for i in range(15)),
        f'<rect x="{x:g}" y="138" width="14" height="386" fill="{pal.tint}"/>',
        f'<rect x="{x + w - 14:g}" y="138" width="14" height="386" fill="{pal.tint}"/>',
        f'<path d="M{x + 14:g} 462C{x + w * 0.32:g} 424 {x + w * 0.62:g} 494 '
        f'{x + w - 14:g} 456v48c0 12-8 20-20 20H{x + 34:g}c-12 0-20-8-20-20Z"'
        f' fill="{pal.light}"/>',
        f'<line x1="{x + 30:g}" y1="150" x2="{x + w - 30:g}" y2="150"'
        f' stroke="{pal.mid}" stroke-width="3" stroke-dasharray="7 8"/>',
    ]
    text, bottom = label(item, pal, cx, 202, w - 52, max_lines=4, max_size=46,
                         show_pill=False, comp_lines=4, budget=238)
    out.append(text)
    out.append(motif(cx, bottom + 8, 460, pal))
    out.append(pill(item, pal, cx, 468, w - 36))
    return "".join(out)


def inhaler_pack(item, pal):
    out = [carton(92, 90, 298, 440, pal), cross_mark(118, 110, pal, 30)]
    text, bottom = label(item, pal, 244, 134, 238, max_lines=4, max_size=46,
                         show_pill=False, comp_lines=3, budget=236)
    out.append(text)
    out.append(motif(244, bottom + 10, 468, pal))
    out.append(pill(item, pal, 244, 478, 262))
    # Metered-dose inhaler in front of its carton.
    out.append(
        f'<rect x="418" y="160" width="56" height="80" rx="10" fill="url(#foil)"/>'
        f'<rect x="418" y="226" width="56" height="12" fill="{pal.mid}"/>'
        f'<path d="M404 238h84v146c24 4 44 16 54 34 6 10 8 20 8 32v34'
        f'c0 16-12 28-28 28h-90c-16 0-28-12-28-28Z" fill="{pal.accent}"/>'
        f'<path d="M488 384c24 4 44 16 54 34 6 10 8 20 8 32v34c0 16-12 28-28 28'
        f'h-34Z" fill="{pal.deep}"/>'
        f'<rect x="420" y="260" width="15" height="190" rx="7" fill="#fff" opacity=".45"/>'
        f'<rect x="404" y="238" width="84" height="14" fill="{pal.deep}"/>')
    return "".join(out)

def vial_pack(item, pal):
    out = [carton(92, 90, 300, 440, pal), cross_mark(118, 110, pal, 30)]
    text, bottom = label(item, pal, 246, 134, 240, max_lines=5, max_size=46,
                         show_pill=False, comp_lines=3, budget=250)
    out.append(text)
    out.append(motif(246, bottom + 10, 468, pal))
    out.append(pill(item, pal, 246, 478, 264))
    if "ampoule" in str(item.get("pack_size", "")).lower():
        out.append(
            f'<path d="M452 206c0-16 10-26 20-26s20 10 20 26c0 30-8 42-8 66'
            f'c14 12 22 30 22 54v168c0 18-12 30-30 30h-8c-18 0-30-12-30-30V326'
            f'c0-24 8-42 22-54 0-24-8-36-8-66Z" fill="{pal.light}"'
            f' stroke="{pal.mid}" stroke-width="4"/>'
            f'<rect x="438" y="372" width="68" height="92" fill="#fff"/>'
            f'<rect x="438" y="372" width="68" height="9" fill="{pal.accent}"/>'
            f'<line x1="454" y1="300" x2="454" y2="500" stroke="#fff"'
            f' stroke-width="9" stroke-linecap="round"/>')
    else:
        out.append(
            f'<rect x="424" y="238" width="96" height="44" rx="10" fill="{NAVY}"/>'
            + "".join(f'<line x1="{438 + i * 14}" y1="246" x2="{438 + i * 14}"'
                      f' y2="274" stroke="#fff" stroke-opacity=".3" stroke-width="5"/>'
                      for i in range(6))
            + f'<rect x="440" y="282" width="64" height="22" fill="{pal.mid}"/>'
              f'<path d="M414 340c0-24 12-36 28-42h60c16 6 28 18 28 42v150'
              f'c0 20-14 34-36 34h-44c-22 0-36-14-36-34Z" fill="{pal.light}"'
              f' stroke="{pal.mid}" stroke-width="4"/>'
              f'<rect x="414" y="372" width="116" height="104" fill="#fff"/>'
              f'<rect x="414" y="372" width="116" height="10" fill="{pal.accent}"/>'
              f'<line x1="434" y1="330" x2="434" y2="506" stroke="#fff"'
              f' stroke-width="10" stroke-linecap="round"/>')
    return "".join(out)


def soft_pack(item, pal, variant="standard"):
    if variant == "tissues":
        out = [f'<path d="M252 170C236 108 268 90 258 50c30 22 48 8 66-12'
               f'c6 34 30 40 48 30-6 38 12 60 2 102Z" fill="#fff"'
               f' stroke="{pal.mid}" stroke-width="4"/>',
               carton(108, 170, 348, 360, pal)]
        out.append(f'<ellipse cx="300" cy="170" rx="88" ry="15" fill="{pal.deep}"/>')
        text, bottom = label(item, pal, 286, 244, 288, max_lines=2, max_size=48,
                             show_pill=False, budget=170)
        out.append(text)
        out.append(motif(286, bottom + 10, 458, pal, pharma=False))
        out.append(pill(item, pal, 286, 466, 300))
        return "".join(out)
    wipes = variant == "wipes"
    x, y, w, h = (92, 160, 416, 368) if wipes else (106, 112, 388, 418)
    cx = x + w / 2
    out = [
        f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="46"'
        f' fill="url(#face)"/>',
        f'<path d="M{x:g} {y + h - 76:g}C{x + w * 0.3:g} {y + h - 118:g} '
        f'{x + w * 0.62:g} {y + h - 30:g} {x + w:g} {y + h - 80:g}'
        f'V{y + h - 46:g}c0 26-20 46-46 46H{x + 46:g}c-26 0-46-20-46-46Z"'
        f' fill="{pal.light}"/>',
        f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="46"'
        f' fill="none" stroke="#c3d2ce" stroke-width="1.5"/>',
        f'<rect x="{x + 20:g}" y="{y + 18:g}" width="{w - 40:g}" height="10"'
        f' rx="5" fill="{pal.mid}" opacity=".7"/>',
        f'<rect x="{x + 24:g}" y="{y + 44:g}" width="18" height="{h - 100:g}"'
        f' rx="9" fill="#fff" opacity=".8"/>',
    ]
    if wipes:
        out.append(f'<rect x="{cx - 100:g}" y="{y + 38:g}" width="200" height="74"'
                   f' rx="37" fill="{pal.accent}"/>'
                   f'<rect x="{cx - 76:g}" y="{y + 55:g}" width="152" height="40"'
                   f' rx="20" fill="{pal.deep}"/>')
        text, bottom = label(item, pal, cx, y + 168, w - 72, max_lines=2,
                             max_size=48, show_pill=False, budget=128)
        out.append(text)
        out.append(pill(item, pal, cx, y + h - 58, w - 60))
        return "".join(out)
    text, bottom = label(item, pal, cx, y + 68, w - 66, max_lines=3,
                         max_size=48, show_pill=False, budget=172)
    out.append(text)
    pill_y = y + h - 52
    cy = max(386, min(414, (bottom + pill_y) / 2 + 10))
    out.append(f'<circle cx="{cx:g}" cy="{cy:g}" r="80" fill="#ffffff"'
               f' fill-opacity=".78"/>')
    out.append(glyph(glyph_kind_for(item), cx, cy, pal, .88))
    out.append(pill(item, pal, cx, pill_y, w - 56))
    return "".join(out)


def soap_pack(item, pal):
    out = [carton(118, 90, 330, 372, pal), cross_mark(144, 110, pal, 30)]
    text, bottom = label(item, pal, 287, 136, 272, max_lines=3, max_size=50,
                         show_pill=False, budget=198)
    out.append(text)
    out.append(motif(287, bottom + 8, 378, pal, pharma=False))
    out.append(pill(item, pal, 287, 386, 288))
    # The bar itself, in front of the carton.
    out.append(
        f'<g transform="rotate(-7 320 484)">'
        f'<rect x="182" y="458" width="276" height="78" rx="39" fill="{pal.mid}"/>'
        f'<rect x="182" y="444" width="276" height="78" rx="39" fill="{pal.light}"/>'
        f'<rect x="210" y="461" width="220" height="44" rx="22" fill="none"'
        f' stroke="{pal.mid}" stroke-width="4"/>'
        f'<path d="M226 464c36-12 78-14 118-8" fill="none" stroke="#fff"'
        f' stroke-width="8" stroke-linecap="round"/></g>')
    return "".join(out)


def card_pack(item, pal, inside=None):
    out = [
        f'<rect x="160" y="52" width="280" height="480" rx="26" fill="url(#face)"/>',
        f'<path d="M160 78c0-14 12-26 26-26h228c14 0 26 12 26 26v34H160Z"'
        f' fill="{pal.accent}"/>',
        f'<rect x="272" y="68" width="56" height="15" rx="7" fill="#f6f8f7"/>',
        f'<rect x="160" y="52" width="280" height="480" rx="26" fill="none"'
        f' stroke="#d5deda" stroke-width="1.5"/>',
    ]
    text, bottom = label(item, pal, 300, 156, 234, max_lines=3, max_size=44,
                         show_pill=False, comp_lines=2, budget=156)
    out.append(text)
    out.append(pill(item, pal, 300, bottom + 16, 244))
    bubble_y = max(298, bottom + 66)
    out.append(f'<rect x="190" y="{bubble_y:g}" width="220" height="{516 - bubble_y:g}"'
               f' rx="30" fill="{pal.tint}" stroke="{pal.mid}" stroke-width="3"/>'
)
    cy = (bubble_y + 516) / 2
    shrink = min(1.0, (516 - bubble_y) / 212)
    if inside == "lip":
        contents = (
            f'<rect x="262" y="{cy - 92:g}" width="76" height="104" rx="16"'
            f' fill="url(#deep)"/>'
            f'<rect x="262" y="{cy + 8:g}" width="76" height="86" rx="14"'
            f' fill="{pal.accent}"/>'
            f'<rect x="262" y="{cy + 2:g}" width="76" height="12" fill="url(#foil)"/>'
            f'<rect x="278" y="{cy - 76:g}" width="13" height="150" rx="6"'
            f' fill="#fff" opacity=".45"/>')
    elif inside == "stick":
        contents = (
            f'<rect x="268" y="{cy - 96:g}" width="64" height="86" rx="28"'
            f' fill="{pal.accent}"/>'
            f'<rect x="276" y="{cy - 14:g}" width="48" height="112" rx="20"'
            f' fill="#fff" stroke="{pal.mid}" stroke-width="4"/>'
            f'<rect x="276" y="{cy + 34:g}" width="48" height="10" fill="{pal.mid}"/>')
    else:
        contents = glyph(glyph_kind_for(item), 300, cy, pal)
    out.append(f'<g transform="translate(300 {cy:g}) scale({shrink:g})'
               f' translate(-300 {-cy:g})">{contents}</g>')
    return "".join(out)


def feeding_bottle(item, pal):
    out = [
        f'<path d="M272 150c0-44 10-62 18-82 3-8 17-8 20 0 8 20 18 38 18 82Z"'
        f' fill="#f3d9c8"/>',
        f'<rect x="238" y="146" width="124" height="46" rx="14" fill="{pal.accent}"/>',
        "".join(f'<line x1="{254 + i * 16}" y1="154" x2="{254 + i * 16}" y2="184"'
                f' stroke="#fff" stroke-opacity=".45" stroke-width="6"'
                f' stroke-linecap="round"/>' for i in range(7)),
        f'<path d="M196 262c0-38 22-58 52-70h104c30 12 52 32 52 70v224'
        f'c0 24-18 38-44 38H240c-26 0-44-14-44-38Z" fill="#ffffff"'
        f' fill-opacity=".88" stroke="{pal.mid}" stroke-width="4"/>',
        f'<path d="M196 330h208v156c0 24-18 38-44 38H240c-26 0-44-14-44-38Z"'
        f' fill="{pal.tint}"/>',
        "".join(f'<line x1="366" y1="{272 + i * 30}" x2="{392 if i % 2 else 384}"'
                f' y2="{272 + i * 30}" stroke="{pal.mid}" stroke-width="4"'
                f' stroke-linecap="round"/>' for i in range(7)),
        f'<rect x="196" y="356" width="208" height="122" fill="#fff"/>',
        f'<rect x="196" y="356" width="208" height="8" fill="{pal.accent}"/>',
    ]
    text, _ = label(item, pal, 300, 392, 178, max_lines=3, max_size=30,
                    category=False, show_pill=False, budget=82)
    out.append(text)
    out.append(pill(item, pal, 300, 486, 200))
    return "".join(out)


def shape_for(item: dict, pal: Palette) -> str:
    form = str(item.get("dosage_form", "")).lower()
    name = str(item.get("name", "")).lower()
    kind = product_image_kind(form)
    # Pack-specific truths the form alone does not carry.
    if form == "gel" and "ml" in str(item.get("pack_size", "")):
        return bottle(item, pal)               # antacid gel bottle, not a tube
    if name.startswith("eno "):
        return jar(item, pal, tall=True)
    if form == "nasal inhaler":
        return card_pack(item, pal, inside="stick")
    if form == "feeding bottle":
        return feeding_bottle(item, pal)
    if "sanitizer" in name or "sanitiser" in name:
        return bottle(item, pal, "pump")
    if form in ("condoms", "tampons"):
        return box_pack(item, pal)
    if form == "cream" and ("moistur" in name or "cold" in name):
        return jar(item, pal)
    if form in ("wipes", "baby wipes"):
        return soft_pack(item, pal, "wipes")
    if form == "tissues":
        return soft_pack(item, pal, "tissues")
    if form in ("shampoo", "baby shampoo", "conditioner", "intimate wash",
                "body wash"):
        return bottle(item, pal, "flip")
    if form in ("hair oil", "baby oil", "glycerin", "rose water",
                "after-shave lotion"):
        return bottle(item, pal, "oil")
    if form == "mouthwash":
        return bottle(item, pal, "mouthwash")
    if form == "talcum powder":
        return bottle(item, pal, "talc")
    if form == "deodorant spray":
        return spray_can(item, pal, sleek=True)
    return {
        "tablet": lambda: tablet_pack(item, pal),
        "capsule": lambda: tablet_pack(item, pal, capsule=True),
        "bottle": lambda: bottle(item, pal),
        "pump-bottle": lambda: bottle(item, pal, "pump"),
        "spray": lambda: spray_can(item, pal),
        "nasal-spray": lambda: nasal_spray(item, pal),
        "inhaler": lambda: inhaler_pack(item, pal),
        "tube": lambda: tube(item, pal),
        "jar": lambda: jar(item, pal),
        "sachet": lambda: sachet(
            item, pal, behind="sachets" in str(item.get("pack_size", ""))),
        "vial": lambda: vial_pack(item, pal),
        "device": lambda: box_pack(item, pal),
        "first-aid": lambda: box_pack(item, pal),
        "soft-pack": lambda: soft_pack(item, pal),
        "soap": lambda: soap_pack(item, pal),
        "lip-balm": lambda: card_pack(item, pal, inside="lip"),
        "card": lambda: card_pack(item, pal),
        "pack": lambda: box_pack(item, pal, kind="cross"),
    }[kind]()


def render(item: dict) -> str:
    pal = palette_for(item)
    desc = (f"Original pack illustration of {item['name']}"
            + (f", {secondary(item)}" if secondary(item) else "")
            + f", {display_form(item.get('dosage_form', ''))}"
            + (f", {item['pack_size']}" if item.get("pack_size") else "")
            + ". Actual pack may vary.")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600"'
        f' role="img" aria-label="{escape("Pack illustration of " + str(item["name"]), {chr(34): "&quot;"})}">'
        f'<title>{escape(str(item["name"]))}</title><desc>{escape(desc)}</desc>'
        f'<style>text{{font-family:{FONT}}}</style><defs>'
        '<linearGradient id="face" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#ffffff"/><stop offset=".72" stop-color="#f2f6f5"/>'
        '<stop offset="1" stop-color="#e2ebe9"/></linearGradient>'
        f'<linearGradient id="deep" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{pal.accent}"/>'
        f'<stop offset="1" stop-color="{pal.deep}"/></linearGradient>'
        '<linearGradient id="foil" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#eef3f4"/><stop offset=".5" stop-color="#c9d4d8"/>'
        '<stop offset="1" stop-color="#e4ebed"/></linearGradient>'
        '<filter id="soft" x="-40%" y="-160%" width="180%" height="420%">'
        '<feGaussianBlur stdDeviation="9"/></filter></defs>'
        '<rect width="600" height="600" fill="#f6f8f7"/>'
        f'<path d="M104 528V248c0-108 88-196 196-196s196 88 196 196v280Z"'
        f' fill="{pal.tint}"/>'
        f'<path d="M126 528V252c0-96 78-174 174-174s174 78 174 174v276" fill="none"'
        f' stroke="{pal.light}" stroke-width="3"/>'
        f'<circle cx="92" cy="132" r="7" fill="{pal.mid}"/>'
        f'<circle cx="516" cy="196" r="5" fill="{pal.mid}"/>'
        f'<circle cx="500" cy="120" r="10" fill="none" stroke="{pal.mid}" stroke-width="3"/>'
        f'<ellipse cx="300" cy="532" rx="186" ry="17" fill="{NAVY}" opacity=".16"'
        ' filter="url(#soft)"/>'
        + shape_for(item, pal)
        + rx_badge(item)
        + txt(300, 578, "Pack illustration · actual pack may vary", 14,
              "#7b8b96", 400, spacing=0.4)
        + "</svg>\n")


# Generic packs for items added after this script last ran: a shape and a
# plain form name, never a guessed product.
FALLBACKS = {
    "tablet": ("Tablets", "tablet"), "capsule": ("Capsules", "capsule"),
    "bottle": ("Syrup / Liquid", "bottle"),
    "pump-bottle": ("Lotion / Wash", "lotion"),
    "spray": ("Spray", "spray"), "nasal-spray": ("Nasal Spray", "nasal spray"),
    "inhaler": ("Inhaler", "inhaler"), "tube": ("Cream / Gel", "cream"),
    "jar": ("Balm / Cream", "balm"), "sachet": ("Powder", "powder"),
    "vial": ("Injection", "injection"), "device": ("Health Device", "device"),
    "first-aid": ("First Aid", "bandage"), "soft-pack": ("Care Pack", "pads"),
    "soap": ("Soap", "soap"), "lip-balm": ("Lip Balm", "lip balm"),
    "card": ("Personal Care", "toothbrush"), "pack": ("Medicine Pack", "pack"),
}


def main() -> None:
    items = json.loads(CATALOG_JSON.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for item in items:
        (OUT / f"{item['sku']}.svg").write_text(render(item), encoding="utf-8")
    for kind, (name, form) in FALLBACKS.items():
        generic = {"sku": f"fallback-{kind}", "name": name, "composition": [],
                   "dosage_form": form, "pack_size": "", "category": "",
                   "prescription_required": False, "blocked": False}
        (OUT / f"fallback-{kind}.svg").write_text(render(generic),
                                                  encoding="utf-8")
    sizes = [p.stat().st_size for p in OUT.glob("*.svg")]
    print(f"{len(items)} SKU illustrations + {len(FALLBACKS)} fallbacks -> {OUT}")
    print(f"total {sum(sizes) / 1024:.0f} KB, largest {max(sizes) / 1024:.1f} KB")


if __name__ == "__main__":
    main()
