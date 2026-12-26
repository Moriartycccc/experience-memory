"""Opt-in CLI for one complete, local, authorized episode."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time

from spec.reference import Store, require
from .episodes import reflect_into, prepare, decision_key
from .local_model import LocalChat, GenerationError
from .streams import codex_rows
from .engine import opaque
from .checks import verified_rows


def load_episode(stream, source, first, last):
    if source == "codex":
        items = (x for x in codex_rows(stream) if x["role"]=="user")
    else:
        items = (json.loads(s) for s in stream if s.strip())
    result = []
    for i, row in enumerate(items, 1):
        if i>=first:
            require(isinstance(row,dict), "invalid row")
            result.append(row)
            require(len(result)<=32, "too many rows")
            if last and i==last:
                break
    if last:
        require(len(result)==last-first+1,"incomplete range")
    return verified_rows(result) if source=="checks" else result


def drafts(db, now, show=False):
    items=[]
    for row in db.run("""SELECT r.*,s.facet,s.family FROM head r JOIN slot s ON r.slot=s.id
                         WHERE s.facet LIKE 'episode.%' ORDER BY r.epoch"""):
        state=row["state"]
        if row["until_at"] is not None and row["until_at"]<=now and state=="live":
            state="expired"
        entry=dict(id=row["facet"],family=row["family"],state=state)
        if state=="live" and show:
            source=db.run("""SELECT e.body FROM evidence v JOIN event e ON e.id=v.event
                             WHERE v.rev=? AND e.role='idea' AND e.erased IS NULL""",
                          (row["id"],)).fetchone()
            if source:
                entry.update(grade=row["grade"], **json.loads(row["payload"]))
                entry["sources"]=json.loads(source["body"])["value"]["sources"]
        items.append(entry)
    return items


def evidence(db, rows, focus, now, *, verified=False):
    """Re-open only exact, live sources from the caller's own copy. No model request."""
    ep = prepare(rows, now, verified=verified)
    k = decision_key(ep, focus)
    src = db.run("""SELECT e.body FROM head h JOIN slot s ON s.id=h.slot
                    JOIN evidence v ON v.rev=h.id JOIN event e ON e.id=v.event
                    WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)
                    AND h.state='live' AND h.cause='episode' AND h.until_at>?
                    AND e.root=? AND e.erased IS NULL AND e.role='idea'""",
                 (*k,now,ep.root)).fetchone()
    require(src, "no active source")
    info = json.loads(src["body"])["value"]
    require(ep.digest == info["digest"], "source changed")
    sources = {line["line"]:(line, ref) for line,ref in zip(ep.lines, ep.refs)}
    quotes = []
    for span in info["sources"]:
        line, ref = sources[span["line"]]
        start,end = span["start"],span["end"]
        require(ref == span["message"] and line["role"] == span["actor"]
                and 0 <= start < end <= len(line["text"]), "bad source link")
        quote = line["text"][start:end]
        require(opaque("span",quote) == span["fingerprint"], "changed quote")
        quotes.append(dict(line=line["line"],actor=line["role"],quote=quote))
    return dict(id=k[2],quotes=quotes)


def reject(db, facet, now):
    row=db.run("""SELECT s.*,h.state FROM slot s JOIN head h ON h.slot=s.id
                  WHERE s.facet=? AND h.cause='episode' AND h.state='live'""",(facet,)).fetchone()
    require(row and facet.startswith("episode."),"not an active draft")
    k=(row["family"],row["subject"],row["facet"],row["context"])
    return db.apply("reject:"+facet,db.epoch,now,"event",eid=opaque("denial",facet),
                    root=opaque("denial-root",facet),actor="user",role="reject",happened=now,k=k)


def open_store(workspace, path, create):
    if path:
        f=Path(path)
        if f.exists():
            test=sqlite3.connect(f.resolve().as_uri()+"?mode=ro",uri=True)
            try:
                require(test.execute("PRAGMA user_version").fetchone()[0]==2,"unknown database")
                require(test.execute("SELECT workspace FROM space").fetchone()[0]==workspace,
                        "workspace mismatch")
            finally:
                test.close()
        else:
            require(create, "no database")
    return Store(workspace,path or ":memory:")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",nargs="?")
    parser.add_argument("--workspace",required=True)
    parser.add_argument("--db")
    parser.add_argument("--source",choices=("messages","codex","checks"),default="messages")
    parser.add_argument("--first",type=int,default=1)
    parser.add_argument("--last",type=int)
    parser.add_argument("--port",type=int,default=8080)
    parser.add_argument("--model",default="local")
    parser.add_argument("--focus",choices=("B","C"),default="B")
    parser.add_argument("--show",action="store_true")
    parser.add_argument("--reject",metavar="DRAFT_ID")
    parser.add_argument("--evidence",action="store_true",
                        help="recheck exact original input locally and print matching quotations")
    args=parser.parse_args()
    trusted = args.source=="checks"
    require(not trusted or args.focus=="C","trusted checks are for work only")
    require(args.first>=1 and (args.last is None or args.last>=args.first),"invalid selection")
    require(not (args.input and args.reject) and (args.db or args.input),"missing input or db")
    require(not args.evidence or (args.input and args.db and not args.reject), "missing original or db")
    db=open_store(args.workspace,args.db,bool(args.input) and not args.evidence)
    try:
        now=int(time.time())
        status="list"
        if args.reject:
            status=reject(db,args.reject,now)["status"]
        if args.input:
            with open(args.input,encoding="utf-8-sig") as stream:
                rows=load_episode(stream,args.source,args.first,args.last)
            if args.evidence:
                print(json.dumps(evidence(db,rows,args.focus,now,verified=trusted),ensure_ascii=False,indent=2))
                return
            status=reflect_into(db,rows,args.focus,LocalChat(args.port,args.model),now,verified=trusted)
        print(json.dumps(dict(status=status,epoch=db.epoch,drafts=drafts(db,now,args.show)),
                         ensure_ascii=False,indent=2))
    finally:
        db.db.close()


if __name__=="__main__":
    try:
        main()
    except GenerationError as e:
        sys.exit(str(e))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,sqlite3.Error,OSError):
        sys.exit("Episode refused. Check format, size, privacy exclusions, scope and snapshot.")
