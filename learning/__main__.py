"""Offline CLI. Nothing is collected unless a named stream is supplied."""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from .streams import rows
from .work import propose, check_regressions
from .engine import Store, Learner, opaque, require


def process(learner, lines, source, now=None, verified=None, environment="local"):
    for row in rows(lines,source):
        if not isinstance(row,dict):
            raise ValueError("object required")
        clock=int(time.time()) if now is None else now
        if source=="codex" and row["role"]=="review":
            propose(learner.store,row,clock)
            learner.stats["review"]+=len(row["tests"])
            if verified:
                check_regressions(learner,row,verified,clock,environment)
        elif source=="checks":
            require(row.get("role")=="tool","expected runner record")
            learner.ingest(row,clock,trusted=True)
        else:
            learner.ingest(row,clock)


def report(learner, now, show=False):
    db=learner.store
    counts={}
    values=[]
    for r in db.run("""SELECT h.*,s.family,s.subject,s.facet,s.context FROM head h
                          JOIN slot s ON h.slot=s.id ORDER BY h.slot"""):
        label = r["state"]
        if label=="live":
            if r["until_at"] is not None and r["until_at"]<=now:
                label="expired"
            else:
                label=r["grade"]
        tag=r["family"]+"."+label
        counts[tag]=counts.get(tag,0)+1
        if show:
            v=dict(family=r["family"],facet=r["facet"],state=label,scope=json.loads(r["context"]))
            if label in ("stated","supported","hypothesis"):
                v.update(json.loads(r["payload"]))
                v["evidence"]=db.explain(r["id"])
            values.append(v)
    out=dict(epoch=db.epoch,heads=counts,actions=dict(learner.stats))
    if show:
        out["decisions"]=values
        if learner.discover:
            out["unconfirmed_pairs"]=learner.matches
    return out


def main():
    p=argparse.ArgumentParser(description="Select an authorized local stream. Defaults to in-memory preview.")
    p.add_argument("input",nargs="?",help="UTF-8 JSONL file or - for stdin")
    p.add_argument("--source",choices=["messages","codex","checks"],default="messages")
    p.add_argument("--workspace",required=True,help="opaque, stable workspace identifier")
    p.add_argument("--db",help="dedicated SQLite path, defaults to RAM")
    p.add_argument("--discover",action="store_true",help="compare new themes in RAM; --show prints matched snippets")
    p.add_argument("--model",help="local verified BGE tokenizer and ONNX folder")
    p.add_argument("--show",action="store_true",help="reveal values and evidence IDs in local terminal")
    p.add_argument("--forget",metavar="EPISODE",help="erase one episode by original opaque episode ID")
    args=p.parse_args()
    if args.discover and not args.model:
        p.error("discovery requires a local encoder")
    if args.forget and (args.input or not args.db):
        p.error("forget needs a database and no input stream")
    if not args.input and not args.db:
        p.error("expected an input stream or --db")
    if args.db:
        f=Path(args.db)
        if f.exists() and (not f.is_file() or f.stat().st_size==0):
            p.error("expected a dedicated memory database")
        if f.exists():
            with sqlite3.connect(f.resolve().as_uri()+"?mode=ro",uri=True) as tmp:
                require(tmp.execute("PRAGMA user_version").fetchone()[0]==2,"wrong database")
                require(tmp.execute("SELECT workspace FROM space").fetchone()[0]==args.workspace,
                        "wrong workspace")
            tmp.close()
        elif not args.input:
            p.error("database not found")
    encoder=None
    if args.model:
        from .semantic import Encoder
        encoder=Encoder(args.model)
    db=Store(args.workspace,args.db or ":memory:")
    try:
        learner=Learner(db,encoder,discover=args.discover)
        if args.input=="-":
            process(learner,sys.stdin,args.source)
        elif args.input:
            with open(args.input,encoding="utf-8-sig") as stream:
                process(learner,stream,args.source)
        elif args.forget:
            db.apply("forget:"+opaque(args.forget),db.epoch,int(time.time()),"forget",
                     root=opaque("episode",args.forget))
        print(json.dumps(report(learner,int(time.time()),args.show),ensure_ascii=False,indent=2))
    finally:
        db.db.close()


if __name__=="__main__":
    try:
        main()
    except (ValueError,TypeError,AttributeError,KeyError,OverflowError,sqlite3.Error,OSError,ImportError) as e:
        sys.exit("Local import stopped ("+type(e).__name__+"). Check input, dependency, workspace or evidence. "
                 "Earlier receipts remain valid. No raw input printed.")
