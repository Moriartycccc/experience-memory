"""Explicit offline archive/index commands. No automatic search of home directories."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys
import time

from .engine import opaque
from .checks import verified_rows
from .association_index import Archive, Index
from .associate import consider, sweep
from .frames import enrich
from .links import withdraw, link_key
from .capacity import room_for_work
from .local_model import LocalChat, GenerationError
from .quick import Inbox
from spec.reference import require


def episodes(stream, checks=False):
    """Stream adjacent lines of the same complete episode without loading a whole file."""
    group=[]
    for line in stream:
        if not line.strip():
            continue
        require(len(line)<=16000,"oversize input")
        r=json.loads(line)
        if group and r["episode"]!=group[-1]["episode"]:
            yield verified_rows(group) if checks else group
            group=[]
        group.append(r)
        require(len(group)<=32,"oversize episode")
    if group:
        yield verified_rows(group) if checks else group


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action",choices=["index","find","consider","sweep","take","status","frame","dismiss"])
    ap.add_argument("--db",required=True)
    ap.add_argument("--workspace",required=True)
    ap.add_argument("--input")
    ap.add_argument("--episode")
    ap.add_argument("--focus",choices=("B","C"),default="B",
                    help="C trusts a structured check stream; do not use it with chat text")
    ap.add_argument("--encoder",default="work/bge-zh")
    ap.add_argument("--model",default="local")
    ap.add_argument("--port",type=int,default=8080)
    ap.add_argument("--decisions",action="store_true",help="extract evidence-backed retrieval cues for a B frame/sweep or require both cues for consider")
    ap.add_argument("--abstract",action="store_true",help="allow rate-limited abstract indexing during sweep")
    ap.add_argument("--details",action="store_true",help="print private source identifiers")
    args=ap.parse_args()
    act=args.action
    require(not args.abstract or act=="sweep","abstract is a sweep option")
    require(not args.decisions or (not args.abstract and act in ("frame","sweep","consider") and args.focus=="B"),
            "decisions requires a B frame, consider or sweep without --abstract")
    path=Path(args.db)
    require(bool(args.episode)==(act in ("take","find","consider","frame","dismiss")), "check episode id")
    require(bool(args.input)==(act=="index"), "check input")
    require(act=="index" or path.is_file(),"no existing database")
    if path.exists():
        check=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
        try:
            require(check.execute("PRAGMA user_version").fetchone()[0]==2,"bad db")
            require(check.execute("SELECT workspace FROM space").fetchone()[0]==args.workspace,
                    "wrong workspace")
        finally:
            check.close()
    if act=="take":
        box=Inbox(path,args.workspace)
        try:
            return {"suggestion":box.take(args.episode,mode="explore")}
        finally:
            box.close()
    db=Archive(args.workspace,path)
    try:
        if act=="status":
            result={"indexed":dict(db.run("SELECT family,count(*) FROM archive GROUP BY family")),
                    "reviews":dict(db.run("SELECT status,count(*) FROM review_log GROUP BY status"))}
            if args.details:
                active=db.run("""SELECT a.content,a.family,i.expires FROM inbox i JOIN archive a ON i.anchor=a.id
                     JOIN revision r ON r.id=i.revision WHERE r.state='live' AND i.consumed IS NULL
                     AND i.expires>? AND r.until_at>? AND NOT EXISTS (
                        SELECT 1 FROM revision newer WHERE newer.slot=r.slot AND newer.epoch>r.epoch)
                     ORDER BY i.expires DESC LIMIT 10""",(int(time.time()),int(time.time())))
                result["pending"]=[{"episode":json.loads(row[0])[0]["episode"],"family":row[1],
                                    "expires":row[2]} for row in active]
            return result
        if act=="dismiss":
            root=opaque("episode",args.episode)
            return {"outcome":withdraw(db,link_key(opaque("association",root),args.focus),int(time.time()))}
        if not room_for_work():
            return {"outcome":"busy"}
        from .semantic import Encoder
        idx=Index(db,Encoder(args.encoder))
        if act=="index":
            counts=Counter()
            with open(args.input,encoding="utf-8-sig") as stream:
                from itertools import islice
                checked=args.focus=="C"
                it=episodes(stream,checked)
                while room_for_work():
                    batch=list(islice(it,32))
                    if not batch:
                        return dict(counts)
                    counts.update(idx.index_many(batch,args.focus,int(time.time()),trusted=checked))
                return {"outcome":"paused",**counts}
        if act=="sweep":
            status,n=sweep(idx,args.focus,LocalChat(args.port,args.model),abstractions=args.abstract,decisions=args.decisions)
            return {"outcome":status,"visited":n}
        anchor=idx.lookup(args.episode)
        require(anchor and anchor["family"]==args.focus,"wrong family or episode")
        if act=="frame":
            return {"outcome":enrich(idx,args.episode,LocalChat(args.port,args.model),idle=room_for_work,decisions=args.decisions)}
        if act=="consider":
            return {"outcome":consider(idx,args.episode,LocalChat(args.port,args.model),
                                       idle=room_for_work,decisions=args.decisions)}
        s=idx.search(args.episode)
        result={"outcome":s.reason,"postings":s.posted,"reranked":s.reranked,
                "candidates":max(0,len(s.pool)-1)}
        if args.details:
            result["selection"]=[{"episode":r[0]["episode"],"similarity":score} for _,r,score in s.pool]
        return result
    finally:
        db.db.close()


if __name__=="__main__":
    try:
        print(json.dumps(main(),ensure_ascii=False,indent=2))
    except (GenerationError,sqlite3.Error,KeyError,ValueError,TypeError,AttributeError,OSError,ImportError):
        sys.exit("Local task stopped. Check the dedicated database, source, model and workspace.")
