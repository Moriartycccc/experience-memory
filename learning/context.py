"""Select durable experience for one task. One local JSON request, no transcript scan."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import sys
import time
import unicodedata

from spec.reference import Store, encode, key, require
from .engine import (STYLE, EXAMPLE, FORMATTING, REPRO, STYLE_VALUE, PRIVATE, DISCARD,
                     LOCAL, PROXY, MAYBE, Learner, opaque, topic_key, validate_check)
from .episodes import DANGER
from .semantic import TOPICS

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "private"
SLUG = re.compile(r"[a-z0-9_.-]{1,64}")
ROUTES = {
    "teach": EXAMPLE,
    "edit_document": FORMATTING,
    "debug": REPRO,
}
FIELDS = {"task", "routes", "scope", "mode", "style", "omit", "topics", "limit", "budget"}


def label(text):
    require(isinstance(text, str), "expected text")
    value = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    require(1 <= len(value) <= 80 and not PRIVATE.search(value) and not DANGER.search(value),
            "invalid label")
    return value


def selected(names, allowed=None):
    require(isinstance(names, list) and len(names) <= 12, "bad selection")
    for name in names:
        require(isinstance(name,str) and SLUG.fullmatch(name) and
                (allowed is None or name in allowed), "unknown selection")
    return names


def task_scope(task):
    return dict(goal=opaque("task", label(task)), artifact="task")


def note_key(task, facet):
    selected([facet])
    return key("B","self","note."+facet,**task_scope(task))


def valid_scope(scope):
    require(isinstance(scope,dict) and set(scope)=={"goal","artifact","environment"},
            "complete work scope required")
    selected(list(scope.values()))
    return scope


def location(workspace, override=None):
    require(isinstance(workspace,str) and 1 <= len(workspace) <= 128 and workspace.strip()==workspace,
            "invalid workspace")
    return Path(override) if override else DEFAULT_DIR / (opaque("space",workspace)+".sqlite")


@contextmanager
def snapshot(path, workspace):
    """A single, read-only snapshot. A miss must not create a database."""
    db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True,
                         timeout=.15, isolation_level=None)
    try:
        db.row_factory=sqlite3.Row
        db.execute("BEGIN")
        require(db.execute("PRAGMA user_version").fetchone()[0]==2,"wrong database")
        row=db.execute("SELECT workspace FROM space WHERE singleton=1").fetchone()
        require(row and row[0]==workspace,"wrong workspace")
        yield db
    finally:
        db.close()


def mute_clause(db, alias="s"):
    """Read-only snapshots made before v0.12 may lack the optional table."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='muted'").fetchone():
        return " AND NOT EXISTS(SELECT 1 FROM muted WHERE slot="+alias+".id)"
    return ""


def slots(db, family, subject, scope, facet=None):
    # Narrow by exact indexed context. Only current heads compete for the budget.
    exact = (" AND s.facet=?" if facet else "")+mute_clause(db)
    return db.execute("""SELECT s.facet, r.id, r.grade, r.epoch, r.since, r.until_at,
                                r.state, r.cause, r.payload
           FROM slot s JOIN revision r ON r.id=(
             SELECT id FROM revision WHERE slot=s.id ORDER BY epoch DESC LIMIT 1)
           WHERE s.family=? AND s.subject=? AND s.context=?"""+exact+"""
             AND r.state='live' AND r.grade IN ('stated','supported')
           ORDER BY (r.grade='stated') DESC,r.epoch DESC LIMIT 48""",
           (family,subject,encode(scope))+((facet,) if facet else ()))


def gather(db, request, now):
    """Accept only explicit task selectors from the host, never free-form tool output."""
    require(isinstance(request,dict) and set(request)<=FIELDS, "unknown selector")
    mode=request.get("mode","execute")
    require(mode in ("execute","advise","objective"),"invalid context mode")
    task=label(request["task"]) if "task" in request else None
    routes=selected(request.get("routes",[]),ROUTES)
    topics=selected(request.get("topics",[]),TOPICS)
    omit=set(selected(request.get("omit",[])))
    limit,budget=request.get("limit",3),request.get("budget",1200)
    require(type(limit) is int and 0<=limit<=8 and type(budget) is int and 2<=budget<=4000,
            "invalid context budget")
    style=request.get("style")
    require(style is None or isinstance(style,str) and style in STYLE_VALUE,"bad style")
    scopes=[]
    if task:
        scopes.append(("B","self",task_scope(task),None,"task"))
        scopes.append(("C","agent",dict(goal=opaque(task),artifact="task",environment="current"),
                       "sequence","task"))
    if "scope" in request:
        scopes.append(("C","agent",valid_scope(request["scope"]),None,"check"))
    def exact(k, origin):
        scopes.append((*k[:2],json.loads(k[3]),k[2],origin))
    for route in routes:
        exact(ROUTES[route],route)
    for topic in topics:
        exact(topic_key(topic),"topic")
    if style is None:
        exact(STYLE,"reply")
    if mode=="objective" or not limit:
        return []
    entries=[]
    if style and "answer_length" not in omit:
        entries.append((0,0,dict(facet="answer_length",source="turn",grade="this_turn",
                                 value=STYLE_VALUE[style])))
    if db is not None:
        seen=set()
        for family,subject,scope,facet,origin in scopes:
            for row in slots(db,family,subject,scope,facet):
                name, rev = row["facet"],row["id"]
                if (rev in seen or name in omit or (facet and name!=facet)
                        or name.startswith(("episode.","link.")) or row["cause"].startswith("link.")
                        or row["since"]>now or (row["until_at"] is not None and row["until_at"]<=now)
                        or (family=="B" and mode=="execute" and row["grade"]!="stated")):
                    continue
                seen.add(rev)
                value=json.loads(row["payload"])["value"]
                text=encode(value)
                if PRIVATE.search(text) or DANGER.search(text):
                    continue
                count=db.execute("""SELECT count(DISTINCT e.root) FROM evidence v
                            JOIN event e ON e.id=v.event WHERE v.rev=? AND e.erased IS NULL
                            AND v.stance='support'""",(rev,)).fetchone()[0]
                item=dict(facet=name,source=origin,grade=row["grade"],revision=rev,
                          episodes=count,value=value)
                priority=3 if origin=="reply" else 1 if row["grade"]=="stated" else 2
                entries.append((priority,-row["epoch"],item))
    chosen=[]
    for _,_,item in sorted(entries,key=lambda x:x[:2]):
        if len(chosen)==limit:
            break
        if len(encode(chosen+[item]))<=budget:
            chosen.append(item)
    return chosen


def read(path, workspace, request, now):
    if not Path(path).exists():
        return dict(epoch=0,items=gather(None,request,now))
    with snapshot(path,workspace) as db:
        epoch=db.execute("SELECT epoch FROM space").fetchone()[0]
        return dict(epoch=epoch,items=gather(db,request,now))


def modify(store, action, data, now):
    """The host supplies a real user statement or trusted checker output, never a guess."""
    require(isinstance(data,dict),"object required")
    episode=data.get("episode")
    require(isinstance(episode,str) and 1<=len(episode)<=256 and episode.strip()==episode,"episode required")
    root=opaque("episode",episode)
    epoch=store.epoch
    if action=="forget":
        require(set(data)=={"episode"},"unexpected input")
        return store.apply("forget:"+opaque(episode),epoch,now,"forget",root=root)
    if action=="check":
        require(set(data)=={"id","episode","at","check"},"expected verified check")
        check=data["check"]
        validate_check(check)
        scope=valid_scope({k:check[k] for k in ("goal","artifact","environment")})
        k=key("C","agent",check["facet"],**scope)
        passed=encode(check["expected"])==encode(check["observed"])
        for role in ("check","failure"):
            eid=opaque("fragment",data["id"],k,role)
            prior=store.run("SELECT root,happened,body FROM event WHERE id=?",(eid,)).fetchone()
            if prior:
                require(prior["body"] and prior["root"]==root and prior["happened"]==data["at"]
                        and (role=="check")==passed and check["performed"] is True
                        and check["attributed"] is True and json.loads(prior["body"])["value"]==check["method"],
                        "changed or erased check")
        learner=Learner(store)
        learner.ingest(dict(data,role="tool"),now,trusted=True)
        return dict(epoch=store.epoch,actions=dict(learner.stats))
    require(action in ("remember","correct","block"),"unknown action")
    expected={"id","episode","task","facet","at"}
    if action!="block":
        expected.add("text")
    if action!="remember":
        expected.add("revision")
    require(set(data)==expected,"unexpected fields")
    uid=data["id"]
    require(isinstance(uid,str) and 1<=len(uid)<=256,"id required")
    at=data["at"]
    require(type(at) is int and 0<=at<=now,"invalid time")
    k=note_key(data["task"],data["facet"])
    value=data.get("text")
    if action!="block":
        require(isinstance(value,str) and value==value.strip() and 2<=len(value)<=300 and
                not any(rx.search(value) for rx in (PRIVATE,DISCARD,DANGER,LOCAL,PROXY,MAYBE))
                and not re.search(r"[\r\n?？]|以[前往]说|执行命令|授权|代为付款",value),
                "not an unambiguous durable instruction")
    eid=opaque("note",uid)
    request="note:"+opaque(action,data)
    if store.run("SELECT 1 FROM receipt WHERE request=?",(request,)).fetchone():
        return dict(epoch=store.epoch,status="replay")
    require(not store.run("SELECT 1 FROM event WHERE id=?",(eid,)).fetchone(),"reused event ID")
    row=store.run("""SELECT r.id,r.since,r.state FROM head r JOIN slot s ON r.slot=s.id
                  WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)""",k).fetchone()
    if action=="remember":
        require(not row,"already recorded; inspect and correct explicitly")
    else:
        require(row and type(data["revision"]) is int and row["id"]==data["revision"]
                and at>=row["since"] and (action=="correct" or row["state"]!="erased"),
                "stale or erased revision")
    role={"remember":"statement","correct":"resolve","block":"reject"}[action]
    result=store.apply(request,epoch,now,"event",eid=eid,root=root,actor="user",
                       role=role,happened=at,k=k,value=value)
    revision=store.run("SELECT id FROM revision WHERE epoch=?",(result["epoch"],)).fetchone()
    if revision:
        result["revision"]=revision[0]
    return result


def inspect(path,workspace,query):
    require(set(query)=={"task","facet"},"one decision only")
    k=note_key(query["task"],query["facet"])
    if not path.exists():
        return {"state":"empty"}
    with snapshot(path,workspace) as db:
        row=db.execute("""SELECT h.id AS revision,h.state,h.since FROM head h JOIN slot s ON h.slot=s.id
                     WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)""",k).fetchone()
        return dict(row) if row else {"state":"empty"}


def dispatch(path, workspace, action, data, now):
    require(isinstance(data,dict),"object required")
    if action=="read":
        return read(path,workspace,data,now)
    if action=="inspect":
        return inspect(path,workspace,data)
    if path.exists():
        with snapshot(path,workspace):
            pass
    else:
        require(action in ("remember","check"),"database not found")
        path.parent.mkdir(parents=True,exist_ok=True)
    store=Store(workspace,path)
    try:
        return modify(store,action,data,now)
    finally:
        store.db.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("read","remember","correct","block","forget","inspect","check"))
    parser.add_argument("--workspace",required=True)
    parser.add_argument("--db",help="dedicated database; otherwise private/<workspace hash>.sqlite")
    args=parser.parse_args()
    raw=sys.stdin.buffer.read(32769)
    require(len(raw)<=32768,"oversize request")
    data=json.loads(raw.decode("utf-8-sig"))
    path=location(args.workspace,args.db)
    answer=dispatch(path,args.workspace,args.action,data,int(time.time()))
    sys.stdout.buffer.write((encode(answer)+"\n").encode("utf8"))


if __name__=="__main__":
    try:
        main()
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError,sqlite3.Error,RecursionError):
        sys.exit("Context operation stopped. Check workspace, input, revision or database. No input echoed.")
