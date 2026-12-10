"""Tools the agent can call. The engine does the work; the model decides and checks. Preheat is ALWAYS looked up here, never recalled."""
import json, base64, os
from pathlib import Path
from .. import config
from ..engine import analyze as A, layout as L, knowledge as K

TOOLS = [
 dict(name="inspect_dxf", description="Analyse the uploaded DXF: pieces grouped by size (count, shape), notes (yellow text), dimensions, red weld leaders with nearest note, centreline, symmetry, warnings. Call first.", input_schema=dict(type="object", properties={}, required=[])),
 dict(name="view_dxf", description="Return an image of the uploaded DXF so you can see the markup.", input_schema=dict(type="object", properties={}, required=[])),
 dict(name="lookup_wps", description="Look up the VR WPS preheat/interpass for a material family and plate thickness (mm). Use this instead of memory.", input_schema=dict(type="object", properties=dict(families=dict(type="array", items=dict(type="string")), thk_a=dict(type="number"), thk_b=dict(type="number")), required=["families", "thk_a"])),
 dict(name="propose_job_spec", description="Save the job spec (job number, material, thickness, part names per piece key, welds with type fillet|plug, size, thickness, wps_families, leader_group for welds that have red leaders). Returns validation issues. Weld sizes must come from the engineer's notes, never from a formula.", input_schema=dict(type="object", properties=dict(spec=dict(type="object")), required=["spec"])),
 dict(name="ask_user", description="Ask the engineer a question and wait. Use for part names, missing weld sizes, thickness/material not in the notes, ambiguous notes. Ask once, all questions together.", input_schema=dict(type="object", properties=dict(question=dict(type="string"), options=dict(type="array", items=dict(type="string"))), required=["question"])),
 dict(name="build_drawings", description="Run the layout engine on the saved spec: A3 sheets (PDF+DXF), weld table, parts list, labelled DXF, automatic checks.", input_schema=dict(type="object", properties={}, required=[])),
 dict(name="view_sheet", description="Return an image of a built sheet (1 = assembly, 2 = parts/details) to check it by eye.", input_schema=dict(type="object", properties=dict(sheet=dict(type="integer")), required=["sheet"])),
 dict(name="save_rule", description="Store a lasting rule the engineer stated (applies to future jobs). Only things the engineer said, not your guesses.", input_schema=dict(type="object", properties=dict(text=dict(type="string"), scope=dict(type="string")), required=["text"])),
 dict(name="request_engine_change", description="Record a limitation the engine cannot handle (new weld type, hand/mirror parts, non-rectangular layout). The engineer will update the code.", input_schema=dict(type="object", properties=dict(text=dict(type="string")), required=["text"])),
 dict(name="finish", description="End the run with a short message: what was built, open items, anything the engineer must confirm.", input_schema=dict(type="object", properties=dict(message=dict(type="string")), required=["message"])),
]


class JobCtx:
    def __init__(self, job_dir):
        self.dir = Path(job_dir)
        self.dxf = next(self.dir.glob("*.dxf"), None) if (self.dir).exists() else None
        self.dxf = self.dir / "input.dxf"
        self.spec_path = self.dir / "spec.json"
        self.out = self.dir / "out"
        self._an = None

    def analysis(self):
        if self._an is None:
            self._an = A.analyze(self.dxf)
        return self._an

    def spec(self):
        return json.loads(self.spec_path.read_text()) if self.spec_path.exists() else None


def _img(path):
    return dict(type="image", source=dict(type="base64", media_type="image/png", data=base64.b64encode(Path(path).read_bytes()).decode()))


def run_tool(ctx, name, args):
    """-> (content, control). content is str or list of blocks; control is None | ('ask', q, opts) | ('finish', msg)"""
    try:
        if name == "inspect_dxf":
            return json.dumps(ctx.analysis(), indent=1)[:12000], None
        if name == "view_dxf":
            p = ctx.dir / "preview.png"
            A.Analysis(ctx.dxf).preview(p)
            return [_img(p)], None
        if name == "lookup_wps":
            return json.dumps(K.select_wps(args["families"], args["thk_a"], args.get("thk_b"))), None
        if name == "propose_job_spec":
            spec = args["spec"]
            issues = L.validate_spec(spec, ctx.analysis())
            ctx.spec_path.write_text(json.dumps(spec, indent=2))
            return json.dumps(dict(saved=True, issues=[dict(level=l, text=t) for l, t in issues])), None
        if name == "ask_user":
            return "", ("ask", args["question"], args.get("options") or [])
        if name == "build_drawings":
            spec = ctx.spec()
            if not spec:
                return "error: no spec saved; call propose_job_spec first", None
            s = L.build(ctx.dxf, spec, ctx.out)
            return json.dumps(dict(parts=s["parts"], welds=s["welds"], checks=s["checks"]), indent=1)[:9000], None
        if name == "view_sheet":
            p = ctx.out / f"sheet{int(args['sheet'])}.png"
            return ([_img(p)] if p.exists() else "error: build first"), None
        if name == "save_rule":
            return f"saved {K.add_rule(args['text'], args.get('scope', 'general'), ctx.dir.name)}", None
        if name == "request_engine_change":
            with open(config.ENGINE_REQUESTS, "a", encoding="utf-8") as f:
                f.write(f"- [{ctx.dir.name}] {args['text']}\n")
            return "recorded for the engineer", None
        if name == "finish":
            return "", ("finish", args["message"])
        return f"error: unknown tool {name}", None
    except Exception as ex:
        return f"error: {type(ex).__name__}: {ex}", None
