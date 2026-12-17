import sys, time, uharfbuzz as hb, skia
def line_path(font, text, size, upem):
    buf = hb.Buffer(); buf.add_str(text); buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True, "liga": True})
    path = skia.Path(); x = 0; s = size / upem
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        g = skia.Path()
        funcs = hb.DrawFuncs()
        funcs.set_move_to_func(lambda x_, y_, p: p.moveTo(x_, -y_))
        funcs.set_line_to_func(lambda x_, y_, p: p.lineTo(x_, -y_))
        funcs.set_quadratic_to_func(lambda a,b,c,d,p: p.quadTo(a,-b,c,-d))
        funcs.set_cubic_to_func(lambda a,b,c,d,e,f,p: p.cubicTo(a,-b,c,-d,e,-f))
        funcs.set_close_path_func(lambda p: p.close())
        funcs.draw_glyph(font, info.codepoint, g)
        m = skia.Matrix(); m.setScaleTranslate(s, s, (x + pos.x_offset) * s, -pos.y_offset * s)
        path.addPath(g, m); x += pos.x_advance
    return path, x * s
def render(fontpath, lines, out, variations=None, width=1400):
    blob = hb.Blob.from_file_path(fontpath); face = hb.Face(blob); font = hb.Font(face)
    if variations: font.set_variations(variations)
    upem = face.upem; rows = []
    for text, size in lines: rows.append((line_path(font, text, size, upem)[0], size))
    h = int(sum(sz * 1.4 for _, sz in rows)) + 40
    surf = skia.Surface(width, h); c = surf.getCanvas(); c.clear(skia.ColorWHITE)
    paint = skia.Paint(AntiAlias=True, Color=skia.ColorBLACK); y = 20
    for p, sz in rows:
        y += sz * 1.1; c.save(); c.translate(20, y); c.drawPath(p, paint); c.restore(); y += sz * 0.3
    surf.makeImageSnapshot().save(out, skia.kPNG)
if __name__ == "__main__":
    t = time.time(); f = sys.argv[1]
    L = [("nnonn oonoo HHOHH nnInn OOIOO", 64), ("Sphinx of black quartz, judge my vow. 0123456789", 40),
         ("The quick brown fox jumps over the lazy dog — warm, a bit 70s, confident.", 18)]
    render(f, L, sys.argv[2]+"_default.png")
    render(f, L, sys.argv[2]+"_xtra.png", {"XTRA": 603, "YTLC": 570, "XOPQ": 140, "wght": 400})
    print("rendered in %.2fs" % (time.time() - t))
