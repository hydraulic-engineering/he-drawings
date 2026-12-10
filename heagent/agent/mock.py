"""Scripted stand-in for the Claude client: used by the tests and as OFFLINE RULES MODE when there is no API key.
It follows the same tool protocol: inspect -> propose spec from the DXF notes -> ask the engineer -> build -> finish."""
import json
from types import SimpleNamespace as NS
from ..engine import layout as L


def _tu(i, name, inp):
    return NS(type="tool_use", id=f"mock_{i}", name=name, input=inp)


class MockClient:
    def __init__(self, job_no, material, thk):
        self.job, self.mat, self.thk = job_no, material or "HARDOX 450", float(thk or 25)
        self.messages = NS(create=self._create)

    def _results(self, messages):
        out = []
        for m in messages:
            if m["role"] == "user" and isinstance(m["content"], list):
                for b in m["content"]:
                    if b.get("type") == "tool_result":
                        out.append(b)
        return out

    def _create(self, **kw):
        msgs = kw["messages"]
        n = len(self._results(msgs))
        if n == 0:
            return NS(stop_reason="tool_use", content=[NS(type="text", text="Offline rules mode: reading the DXF."), _tu(0, "inspect_dxf", {})])
        if n == 1:
            an = json.loads(self._results(msgs)[0]["content"])
            job = self.job or (an["job_numbers"] or ["E-00000"])[0]          # the number the engineer typed wins
            spec = L.default_spec(an, job, self.mat, self.thk)
            return NS(stop_reason="tool_use", content=[_tu(1, "propose_job_spec", {"spec": spec})])
        if n == 2:
            q = "Offline rules mode drafted the part names and weld sizes from the DXF notes. Confirm or edit them in the spec, then answer OK."
            return NS(stop_reason="tool_use", content=[_tu(2, "ask_user", {"question": q, "options": ["OK, build"]})])
        if n == 3:
            return NS(stop_reason="tool_use", content=[_tu(3, "build_drawings", {})])
        return NS(stop_reason="tool_use", content=[_tu(4, "finish", {"message": "Built in offline rules mode. Part names are generic: check them, the weld sizes and the open items on the review page."})])
