"""Cross-episode induction and forward-only observation in one authorized workspace."""
import json
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from spec.reference import Store, key, require, HYPOTHESIS_TTL
from .engine import opaque
from .episodes import prepare, NO_PROFILE
from .link_model import propose, assess

MAX_EXCLUSIONS = 2


def link_key(track, focus):
    require(isinstance(track,str) and 0<len(track)<=128 and focus in ("B","C"), "invalid track")
    facet = "link."+opaque("track",track,focus)
    if focus=="B":
        return key("B","self",facet,goal="suggestion")
    return key("C","agent",facet,goal="suggestion",artifact="workflow",environment="local")


class LinkStore(Store):
    def _operation(self, op):
        return self._transition if op=="link" else super()._operation(op)

    def current(self, k):
        return self.run("""SELECT h.* FROM head h JOIN slot s ON s.id=h.slot
            WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)""",k).fetchone()

    def _transition(self, now, *, k, action, ids, fields=None, boundary=""):
        require(k[2].startswith("link."), "wrong namespace")
        sid = self._slot(k)
        old = self._head(sid)
        keep = []
        if old:
            require(old["state"]=="live" and now<old["until_at"], "inactive")
            keep = [r[0] for r in self.run("SELECT event FROM evidence WHERE rev=?", (old["id"],))]
        docs = [self._get(e) for e in keep+ids]
        require(len(docs)==len({r["root"] for r in docs}), "reused root")
        require(all(r["role"]=="idea" and r["actor"]=="model" and
                    json.loads(r["body"])["slot"]==sid for r in docs), "unbound record")
        cause = "link."+action
        if action=="proposed":
            require(not old and len(ids)>=2 and fields, "initial evidence required")
            body = dict(fields, matches=0, exclusions=[], predicted_at=now, last_seen=now)
            until = now + HYPOTHESIS_TTL
        else:
            require(old and len(ids)==1 and fields is None, "unexpected revision")
            body = json.loads(old["payload"])
            require(docs[-1]["effective"]>body["last_seen"], "older than prediction")
            body["last_seen"] = docs[-1]["effective"]
            until = old["until_at"]
            if action=="match":
                body["matches"]+=1
                until = now + HYPOTHESIS_TTL
            elif action=="narrow":
                require(boundary and len(body["exclusions"])<MAX_EXCLUSIONS,"missing or excessive limit")
                body["exclusions"].append(boundary)
                body["matches"]=0
                body["predicted_at"]=now
                body["last_seen"]=now
                until=now+HYPOTHESIS_TTL
            elif action=="pause":
                return self._change(sid,now,"disputed",cause,control=keep,counter=ids)
            else:
                raise ValueError("invalid update")
        # Never allow an exception to broaden the original scope. The claim,
        # alternative, and both forecasts are frozen even when a boundary changes.
        limits = [body["limit"]] + body["exclusions"]
        body["value"] = (body["claim"] if k[0]=="B" else
                         {"step":body["action"],"verify":body["test"],"except":" / ".join(limits)})
        return self._change(sid,now,"live",cause,grade="supported" if body["matches"]>=2 else "hypothesis",
                            payload=body,until=until,control=keep+ids)

    def inspect_link(self, k, now, show=False):
        r=self.current(k)
        if not r:
            return {"state":"empty"}
        state=r["state"]
        if state=="live" and now>=r["until_at"]:
            state="expired"
        result={"state":state,"revision":r["id"],"cause":r["cause"]}
        if state=="live":
            body=json.loads(r["payload"])
            result.update(grade=r["grade"],matches=body["matches"],expires=r["until_at"],
                          limits=len(body["exclusions"]))
            if show:
                result["hypothesis"]=body
        return result


def _normal(text):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",text).casefold())


def _signatures(ep):
    # Ignore the assistant and formatting when checking replays.
    texts=[_normal(r["text"]) for r in ep.lines if r["role"]!="assistant"]
    return sorted({opaque("whole","".join(texts))} |
                  {opaque("fragment",s) for s in texts if len(s)>=12})


def _source(ep, k, refs, vote):
    spans=[]
    byline={x["line"]:(x,r) for x,r in zip(ep.lines,ep.refs)}
    for _,turn,text,offset in refs:
        line,mid=byline[turn]
        require(line["role"]!="assistant" and line["text"][offset:offset+len(text)]==text,
                "invalid evidence")
        spans.append(dict(message=mid,actor=line["role"],start=offset,end=offset+len(text),
                          fingerprint=opaque("span",text)))
    meta=dict(digest=ep.digest,signatures=_signatures(ep),spans=spans,vote=vote)
    return dict(eid=opaque("link-input",k,ep.root),root=ep.root,actor="model",role="idea",
                happened=ep.at,k=k,value=meta)


def _preflight(db,k,groups,now,trusted):
    cases=[]
    seen=set()
    messages=set()
    signatures=set()
    normalized=[]
    for rows in groups:
        ep=prepare(rows,now,verified=trusted)
        if k[0]=="B" and any(NO_PROFILE.search(x["text"]) for x in ep.lines if x["role"]=="user"):
            return "veto", []
        if ep.root in seen or messages.intersection(ep.refs):
            return "duplicate", []
        if db.run("SELECT 1 FROM event WHERE root=? AND erased IS NOT NULL",(ep.root,)).fetchone():
            return "erased", []
        seen.add(ep.root)
        messages.update(ep.refs)
        sigs=_signatures(ep)
        raw="".join(_normal(x["text"]) for x in ep.lines if x["role"]!="assistant")
        if not raw:
            return "no_source", []
        if signatures.intersection(sigs) or any(SequenceMatcher(None,raw,x,autojunk=False).ratio()>=.92
                                               for x in normalized):
            return "duplicate", []
        signatures.update(sigs)
        normalized.append(raw)
        cases.append(ep)
    return "ok", cases


def _save(db,k,epoch,now,action,sources,**opts):
    ops=[("event",s) for s in sources]
    ids=[s["eid"] for s in sources]
    if action not in ("unclear","outside","excluded"):
        ops.append(("link",dict(k=k,action=action,ids=ids,**opts)))
    db.batch("link:"+opaque(k,ids),epoch,now,ops)
    return action


def discover(db, k, groups, now, model, *, trusted=False, required_index=None):
    """groups is a small candidate pool; the model, not the caller, chooses which cases connect."""
    require(2<=len(groups)<=6,"need 2-6 episodes")
    require(sum(len(r["text"]) for group in groups for r in group)<=3000,"pool too large")
    epoch=db.epoch
    if db.current(k):
        return "existing"
    status,cases=_preflight(db,k,groups,now,trusted)
    if status!="ok":
        return status
    status,result=propose(model,cases,k[0])
    if not result:
        return status
    fields,refs,labels=result
    picked=defaultdict(list)
    for label in dict.fromkeys(labels):
        picked[refs[label][0]].append(refs[label])
    if required_index is not None and not picked.get(required_index):
        return 'unrelated_anchor'
    # Even uncited records were visible in discovery. They are never eligible
    # as future tests and deletion must invalidate any decision exposed to them.
    sources=[_source(ep,k,picked[i],"origin" if picked[i] else "context") for i,ep in enumerate(cases)]
    return _save(db,k,epoch,now,"proposed",sources,fields=fields)


def observe(db,k,rows,now,model,*,trusted=False):
    epoch=db.epoch
    old=db.current(k)
    if not old or old["state"]!="live" or old["until_at"]<=now:
        return "inactive"
    status,cases=_preflight(db,k,[rows],now,trusted)
    if status!="ok":
        return status
    ep=cases[0]
    prior=json.loads(old["payload"])
    known=db.run("""SELECT root,body FROM event WHERE role='idea' AND erased IS NULL
                    AND json_extract(body,'$.slot')=?""",(old["slot"],))
    sigs=set(_signatures(ep))
    for item in known:
        meta=json.loads(item["body"])["value"]
        if item["root"]==ep.root:
            return "replayed" if meta["digest"]==ep.digest else "same_episode"
        if sigs.intersection(meta["signatures"]):
            return "duplicate"
    if min(r["at"] for r in rows)<=max(prior["predicted_at"],prior["last_seen"]):
        return "history_only"
    # Prediction labels vary by episode. The blind call has no access to past success counts.
    swap=int(opaque(k,ep.root)[0],16)%2
    vote,quotes,boundary=assess(model,ep,k[0],prior,swap)
    if vote=="match" and k[0]=="C" and not any(x["role"]=="check" and x["line"]==ref[1]
                                               for ref in quotes for x in ep.lines):
        vote="unclear"
    if vote=="narrow" and (len(prior["exclusions"])>=MAX_EXCLUSIONS or boundary in prior["exclusions"]):
        vote="pause"
    return _save(db,k,epoch,now,vote,[_source(ep,k,quotes,vote)],boundary=boundary)


def withdraw(db,k,now):
    r=db.current(k)
    require(r and r["state"] in ("live","disputed"),"no active track")
    ident=opaque("withdraw",k)
    return db.apply("withdraw:"+ident,db.epoch,now,"event",eid=ident,root=ident,
                    actor="user",role="reject",happened=now,k=k)["status"]


def trace(db,k,rows,now,*,trusted=False):
    """Verify one contributing episode against the caller's exact input."""
    state=db.inspect_link(k,now)
    require(state["state"]=="live","no readable decision")
    ep=prepare(rows,now,verified=trusted)
    row=db.run("""SELECT e.body FROM event e JOIN evidence x ON x.event=e.id
                  WHERE x.rev=? AND e.root=? AND e.erased IS NULL""",(state["revision"],ep.root)).fetchone()
    require(row,"unrelated episode")
    meta=json.loads(row["body"])["value"]
    require(meta["digest"]==ep.digest,"changed episode")
    source=dict(zip(ep.refs,ep.lines))
    result=[]
    for span in meta["spans"]:
        text=source[span["message"]]["text"][span["start"]:span["end"]]
        require(opaque("span",text)==span["fingerprint"],"changed evidence")
        result.append(text)
    return {"vote":meta["vote"],"quotes":result}
