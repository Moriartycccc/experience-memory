"""Local stream adapters. Chat text is not trusted verification."""
from datetime import datetime
import json
import re
from .engine import opaque


def codex_rows(lines):
    """One opt-in transcript. No tools, hidden prompts or assistant text sent to the encoder."""
    session = None
    pending = {}
    failed = {}
    for line in lines:
        row = json.loads(line)
        p = row.get("payload",{})
        typ = p.get("type")
        if row.get("type")=="session_meta":
            session=p.get("id")
            pending.clear()
            failed.clear()
            continue
        if not session or row.get("type")!="response_item":
            continue
        if typ=="message" and p.get("role")=="user":
            msg="\n".join(x.get("text","") for x in p.get("content",[]) if x.get("type")=="input_text").strip()
            if not msg or msg.startswith(("# AGENTS.md","<","# Files mentioned by the user:")):
                continue
            yield dict(role="user",id=opaque(session,row["timestamp"],msg),episode=session,
                       at=int(datetime.fromisoformat(row["timestamp"]).timestamp()),text=msg)
        elif typ in ("custom_tool_call","function_call") and p.get("name") in ("exec","exec_command"):
            source=p.get("input",p.get("arguments",""))
            # Never execute transcript commands. Only recognize a test discovery scope.
            hits=re.findall(r"\bpython(?:\.exe)?(?: -B)? -m unittest discover -s ([a-zA-Z0-9_.-]+)", source)
            if len(hits)==1 and p.get("call_id"):
                pending[p["call_id"]]=hits[0]
        elif typ in ("custom_tool_call_output","function_call_output"):
            suite=pending.pop(p.get("call_id"),None)
            if not suite:
                continue
            raw=p.get("output","")
            out=raw if isinstance(raw,str) else "\n".join(x.get("text","") for x in raw if isinstance(x,dict))
            out=out.replace("\r","")
            ends=re.findall(r"^Ran (\d+) tests? in [0-9.]+s\s*\n(OK(?: \(.*\))?|FAILED .*)$",out,re.M)
            if len(ends)!=1:
                continue
            n,status=ends[0]
            if status.startswith("FAILED"):
                tests=re.findall(r"^(?:FAIL|ERROR): (test_\w+)\s+\(",out,re.M)
                failed[suite]=(int(n),tests)
            elif status=="OK" and suite in failed:
                size,tests=failed.pop(suite)
                if size==int(n) and tests:
                    yield dict(role="review",at=int(datetime.fromisoformat(row["timestamp"]).timestamp()),
                               episode=session,id=opaque(session,p["call_id"]),suite=suite,
                               tests=tests[:3],size=size)


def rows(lines, source):
    if source=="codex":
        yield from codex_rows(lines)
    else:
        for line in lines:
            if line.strip():
                yield json.loads(line)
