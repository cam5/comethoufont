import sys, io, time
from fontTools.ttLib import TTFont
from fontTools import subset
from fontTools.varLib import instancer
U = "U+0020-007E,U+00A0-00FF,U+0131,U+0152-0153,U+02C6,U+02DA,U+02DC,U+2013-2014,U+2018-201E,U+2022,U+2026,U+2039-203A,U+20AC,U+2122,U+2212"
def rt(tt):
    b = io.BytesIO(); tt.save(b); b.seek(0); return TTFont(b)
def w2(tt):
    tt = rt(tt)
    tt.ensureDecompiled(); o = subset.Options(); o.layout_features = ["*"]; o.flavor = "woff2"
    s = subset.Subsetter(o); s.populate(unicodes=subset.parse_unicodes(U)); s.subset(tt)
    b = io.BytesIO(); tt.flavor = "woff2"; tt.save(b); return len(b.getvalue()) / 1024
f = sys.argv[1]; t = time.time(); axes = {a.axisTag: a for a in TTFont(f)["fvar"].axes}
full = w2(TTFont(f))
wl = {k: ((max(a.minValue, 300), min(max(a.defaultValue, 300), 800), min(a.maxValue, 800)) if k == "wght" else a.defaultValue) for k, a in axes.items()}
wonly = w2(instancer.instantiateVariableFont(TTFont(f), wl))
static = w2(instancer.instantiateVariableFont(TTFont(f), {k: a.defaultValue for k, a in axes.items()}))
print(f"{f.split('/')[-1][:42]:44s} axes={len(axes):2d} fullVF {full:5.0f}KB  wght-only {wonly:4.0f}KB  static {static:3.0f}KB  {time.time()-t:.1f}s")
