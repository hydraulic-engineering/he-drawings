"""Agent run: Claude (or the mock) calls tools until finish. ask_user pauses the run; resume() continues after the answer."""
import json, copy
from pathlib import Path
from .. import config
from .tools import TOOLS, JobCtx, run_tool
from .prompts import system_prompt
from .mock import MockClient

MAX_TURNS = 30


def make_client(job_no, material, thk):
    if config.API_KEY:
        import anthropic
        return anthropic.Anthropic(api_key=config.API_KEY), "claude"
    return MockClient(job_no, material, thk), "offline"


def _blocks(content):
    out = []
    for b in content:
        if b.type == "text":
            out.append(dict(type="text", text=b.text))
        elif b.type == "tool_use":
            out.append(dict(type="tool_use", id=b.id, name=b.name, input=b.input))
    return out


def _strip_images(messages):
    m = copy.deepcopy(messages)
    for msg in m:
        if isinstance(msg["content"], list):
            for b in msg["content"]:
                if b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    b["content"] = [dict(type="text", text="[image shown earlier]") if x.get("type") == "image" else x for x in b["content"]]
    return m


def run(job_dir, meta, answer=None, log=lambda *a: None, client=None):
    """meta: dict(job_no, material, thk, notes). State lives in job_dir/agent_state.json. Returns dict(status=waiting|done|error, ...)"""
    job_dir = Path(job_dir); ctx = JobCtx(job_dir); sp = job_dir / "agent_state.json"
    client_obj, mode = (client, "custom") if client else make_client(meta.get("job_no"), meta.get("material"), meta.get("thk"))
    st = json.loads(sp.read_text()) if sp.exists() else dict(messages=[dict(role="user", content="Process the uploaded DXF into the drawing set.")], pending=None)
    msgs = st["messages"]
    if st.get("pending"):
        if answer is None:
            return dict(status="waiting", question=st["pending"]["question"], options=st["pending"].get("options", []))
        msgs.append(dict(role="user", content=[dict(type="tool_result", tool_use_id=st["pending"]["id"], content=f"Engineer answered: {answer}")]))
        st["pending"] = None
    system = system_prompt(meta.get("job_no"), meta.get("material"), meta.get("thk"), meta.get("notes"))
    for _ in range(MAX_TURNS):
        try:
            resp = client_obj.messages.create(model=config.MODEL, max_tokens=8000, system=system, tools=TOOLS, messages=_strip_images(msgs[:-1]) + msgs[-1:])
        except Exception as ex:
            sp.write_text(json.dumps(st)); return dict(status="error", error=f"{type(ex).__name__}: {ex}", mode=mode)
        msgs.append(dict(role="assistant", content=_blocks(resp.content)))
        for b in resp.content:
            if b.type == "text" and b.text.strip():
                log("agent", b.text.strip())
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            sp.write_text(json.dumps(st)); return dict(status="done", message=" ".join(b.text for b in resp.content if b.type == "text"), mode=mode)
        results = []
        for b in uses:
            log("tool", f"{b.name} {json.dumps(b.input)[:200]}")
            content, ctl = run_tool(ctx, b.name, b.input)
            if ctl and ctl[0] == "ask":
                st["pending"] = dict(id=b.id, question=ctl[1], options=ctl[2])
                sp.write_text(json.dumps(st)); return dict(status="waiting", question=ctl[1], options=ctl[2], mode=mode)
            if ctl and ctl[0] == "finish":
                results.append(dict(type="tool_result", tool_use_id=b.id, content="ok"))
                msgs.append(dict(role="user", content=results)); sp.write_text(json.dumps(st))
                return dict(status="done", message=ctl[1], mode=mode)
            results.append(dict(type="tool_result", tool_use_id=b.id, content=content))
        msgs.append(dict(role="user", content=results))
        # keep context small: old images are replaced by a note
        st["messages"] = msgs
        sp.write_text(json.dumps(st))
    return dict(status="error", error="agent did not finish within the turn limit", mode=mode)
