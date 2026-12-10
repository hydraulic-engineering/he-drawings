"""Entry points for the browser (Pyodide web worker). JSON in, JSON out; files stay in the in-browser file system."""
import json, os
from .engine import analyze as A, layout as L

_fonts_ready = False


def setup_fonts():
    """the browser has no system fonts: give ezdxf the TTF fonts that ship with matplotlib"""
    global _fonts_ready
    if _fonts_ready:
        return
    import matplotlib
    from ezdxf.fonts import fonts
    fd = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    fonts.font_manager.clear()
    fonts.font_manager.build([fd], support_dirs=False)
    _fonts_ready = True


def analyze(path):
    return json.dumps(A.analyze(path))


def draft(an_json, job, material, thk, notes=""):
    return json.dumps(L.default_spec(json.loads(an_json), job, material, float(thk), notes))


def validate(spec_json, an_json):
    return json.dumps([dict(level=l, text=t) for l, t in L.validate_spec(json.loads(spec_json), json.loads(an_json))])


def build(path, spec_json, out_dir):
    setup_fonts()
    s = L.build(path, json.loads(spec_json), out_dir, log=lambda *a: None)
    files = []
    for root, _, names in os.walk(out_dir):
        for n in names:
            files.append(os.path.relpath(os.path.join(root, n), out_dir).replace("\\", "/"))
    return json.dumps(dict(summary=s, files=sorted(files)))
