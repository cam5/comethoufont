"""Agent-side proofs: HarfBuzz shaping + Skia raster, no browser. Always real text, never single glyphs.
Images are for texture, rhythm and character; measurable things are checked by numbers elsewhere."""
from __future__ import annotations

from pathlib import Path

import skia
import uharfbuzz as hb

SPACING = ["nnonn oonoo HHOHH nnInn OOIOO", "hamburgefonstiv HAMBURGEFONSTIV", "0123456789 $12,480.75 (35%)"]
PARAGRAPH = ("Good type makes a page feel inevitable. Every letter carries the same weight of attention; the "
             "rhythm of stems and counters sets a pace the reader never has to think about. When it works, the "
             "words seem to arrive by themselves, warm and sure, and the reader stays.")
INK, PAPER = skia.ColorSetRGB(20, 18, 16), skia.ColorWHITE


class Face:
    def __init__(self, path, variations: dict | None = None):
        self.path = str(path)
        blob = hb.Blob.from_file_path(self.path)
        self.face = hb.Face(blob)
        self.font = hb.Font(self.face)
        self.upem = self.face.upem
        if variations:
            self.font.set_variations({k: float(v) for k, v in variations.items()})
        self.funcs = hb.DrawFuncs()
        self.funcs.set_move_to_func(lambda x, y, p: p.moveTo(x, -y))
        self.funcs.set_line_to_func(lambda x, y, p: p.lineTo(x, -y))
        self.funcs.set_quadratic_to_func(lambda a, b, c, d, p: p.quadTo(a, -b, c, -d))
        self.funcs.set_cubic_to_func(lambda a, b, c, d, e, f, p: p.cubicTo(a, -b, c, -d, e, -f))
        self.funcs.set_close_path_func(lambda p: p.close())

    def shape(self, text: str, size: float, features: dict | None = None, tracking: float = 0.0):
        """Returns (skia.Path at size, advance width in px)."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.font, buf, {"kern": True, "liga": True, **(features or {})})
        s = size / self.upem
        path, x = skia.Path(), 0.0
        track = tracking * self.upem / 1000
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            g = skia.Path()
            self.font.draw_glyph(info.codepoint, self.funcs, g)
            m = skia.Matrix()
            m.setScaleTranslate(s, s, (x + pos.x_offset) * s, -pos.y_offset * s)
            path.addPath(g, m)
            x += pos.x_advance + track
        return path, x * s

    def wrap(self, text: str, size: float, width: float, **kw) -> list[str]:
        words, lines, cur = text.split(), [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if cur and self.shape(t, size, **kw)[1] > width:
                lines.append(cur)
                cur = w
            else:
                cur = t
        return lines + ([cur] if cur else [])


class Sheet:
    """A vertical stack of rows drawn onto one canvas."""

    def __init__(self, width=1400, pad=40):
        self.width, self.pad, self.rows, self.h = width, pad, [], pad

    def text(self, face: Face, text: str, size: float, lh: float = 1.3, blur: float = 0, wrap=True, **kw):
        lines = face.wrap(text, size, self.width - 2 * self.pad, **kw) if wrap else [text]
        for ln in lines:
            self.rows.append(("t", face, ln, size, self.h + size, blur, kw))
            self.h += size * lh
        return self

    def label(self, text: str, face: Face, size=15):
        self.rows.append(("l", face, text, size, self.h + size, 0, {}))
        self.h += size * 1.8
        return self

    def gap(self, px=24):
        self.h += px
        return self

    def save(self, out: Path) -> Path:
        surf = skia.Surface(self.width, int(self.h + self.pad))
        c = surf.getCanvas()
        c.clear(PAPER)
        for kind, face, text, size, y, blur, kw in self.rows:
            p, _ = face.shape(text, size, **kw)
            paint = skia.Paint(AntiAlias=True, Color=INK if kind == "t" else skia.ColorSetRGB(120, 114, 108))
            if blur:
                paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
            c.save()
            c.translate(self.pad, y)
            c.drawPath(p, paint)
            c.restore()
        out = Path(out)
        surf.makeImageSnapshot().save(str(out), skia.kPNG)
        return out


def proof_sheet(font_path, out: Path, variations: dict | None = None, label: str = "", label_font=None,
                width=1400, tracking=0.0) -> Path:
    """Standard proof: spacing strings, paragraph at three sizes, blurred paragraph (texture/colour)."""
    f = Face(font_path, variations)
    lf = Face(label_font, None) if label_font else f
    s = Sheet(width)
    if label:
        s.label(label, lf, 18)
    for t in SPACING:
        s.text(f, t, 54, 1.25, wrap=False, tracking=tracking)
    s.gap()
    for size in (28, 18, 13):
        s.text(f, PARAGRAPH, size, 1.4, tracking=tracking).gap(14)
    s.text(f, PARAGRAPH, 18, 1.4, blur=2.2, tracking=tracking)
    return s.save(out)


def compare_sheet(entries: list[tuple[str, str, dict | None]], out: Path, text: str = PARAGRAPH, size=22,
                  width=1400, label_font=None) -> Path:
    """Same paragraph in several fonts, stacked, each with a label. entries: (label, font path, variations)."""
    s = Sheet(width)
    lf = Face(label_font) if label_font else None
    for label, path, var in entries:
        f = Face(path, var)
        s.label(label, lf or f, 16)
        s.text(f, "nnonn oonoo HHOHH  Rag & rhythm 0123", size * 1.8, 1.2, wrap=False)
        s.text(f, text, size, 1.4).gap(30)
    return s.save(out)
