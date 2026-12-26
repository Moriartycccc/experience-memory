"""Process a bounded pool of episodes, then judge each new episode independently."""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from .links import LinkStore, link_key, discover, observe, withdraw, trace
from .local_model import LocalChat, GenerationError
from .checks import verified_rows
from spec.reference import require


def load(stream, checked):
    groups={}
    n=0
    for line in stream:
        if not line.strip():
            continue
        n+=1
        require(n<=192 and len(line)<=16000,"input too large")
        row=json.loads(line)
        require(isinstance(row,dict),"invalid event")
        groups.setdefault(row["episode"],[]).append(row)
    return [verified_rows(rows) if checked else rows for rows in groups.values()]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("operation",choices=["discover","observe","trace","show","withdraw"])
    ap.add_argument("input",nargs="?")
    ap.add_argument("--workspace",required=True)
    ap.add_argument("--track",required=True,help="stable opaque id; never supplied to the model")
    ap.add_argument("--focus",choices=["B","C"],default="B")
    ap.add_argument("--source",choices=["messages","checks"],default="messages")
    ap.add_argument("--db",required=True)
    ap.add_argument("--port",type=int,default=8080)
    ap.add_argument("--model",default="local")
    ap.add_argument("--details",action="store_true",help="print private hypothesis text locally")
    args=ap.parse_args()
    act=args.operation
    trusted=args.source=="checks"
    require(not trusted or args.focus=="C","only C can read checks")
    require(bool(args.input)==(act in ("discover","observe","trace")),"wrong inputs")
    path=Path(args.db)
    require(path.is_file() or act=="discover","no existing database")
    if path.exists():
        tmp=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
        try:
            require(tmp.execute("PRAGMA user_version").fetchone()[0]==2,"not a memory database")
            require(tmp.execute("SELECT workspace FROM space").fetchone()[0]==args.workspace,
                    "wrong workspace")
        finally:
            tmp.close()
    db=LinkStore(args.workspace,path)
    try:
        k=link_key(args.track,args.focus)
        t=int(time.time())
        result={}
        if args.input:
            with open(args.input,encoding="utf-8-sig") as f:
                groups=load(f,trusted)
            if act=="discover":
                result["outcome"]=discover(db,k,groups,t,LocalChat(args.port,args.model),trusted=trusted)
            else:
                require(len(groups)==1,"supply one new episode")
                if act=="observe":
                    result["outcome"]=observe(db,k,groups[0],t,LocalChat(args.port,args.model),trusted=trusted)
                else:
                    result["evidence"]=trace(db,k,groups[0],t,trusted=trusted)
        elif act=="withdraw":
            result["outcome"]=withdraw(db,k,t)
        result.update(db.inspect_link(k,int(time.time()),args.details))
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:
        db.db.close()


if __name__=="__main__":
    try:
        main()
    except GenerationError as exc:
        sys.exit(str(exc))
    except (ValueError,TypeError,AttributeError,KeyError,IndexError,sqlite3.Error,OSError):
        sys.exit("Cannot use this selection. Check input, context, authorization, clock and active version.")
