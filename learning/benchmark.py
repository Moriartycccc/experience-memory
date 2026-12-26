"""Repeatable opt-in local benchmark. Builds synthetic records in a temporary folder."""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
import threading
import time

from .association_index import Index, Archive
from .scale_cases import probes, background, work_pool
from .fresh_cases import fresh
from .quick import Inbox
from .semantic import Encoder
from .capacity import room_for_work


def percentiles(series):
    data=sorted(series)
    return {label:round(data[int(q*(len(data)-1))],6) for label,q in
            (("median",.5),("p95",.95),("p99",.99),("max",1))}


def timed_read(box, rounds):
    times=[]
    for _ in range(rounds):
        start=time.perf_counter_ns()
        box.take("piano",mode="explore")
        times.append((time.perf_counter_ns()-start)/1e6)
    return percentiles(times)


def concurrent_read(enc,path,box,rounds):
    start=threading.Event()
    stop=threading.Event()
    stats=[]
    def run():
        other=Archive("fiction",path)
        try:
            worker=Index(other,enc)
            while not stop.is_set():
                worker.search("piano")
                stats.append(1)
                start.set()
        finally:
            other.db.close()
    thread=threading.Thread(target=run,daemon=True)
    thread.start()
    try:
        if not start.wait(timeout=10):
            raise RuntimeError("background benchmark did not start")
        metrics=timed_read(box,rounds)
    finally:
        stop.set()
        thread.join(timeout=5)
    return metrics,len(stats)


def trial(db,idx,box,size,rounds,path):
    old,new,targets=probes()
    seconds=time.perf_counter()
    def index(groups,family):
        for n,row in enumerate(groups):
            if n%256==0 and not room_for_work():
                raise RuntimeError("benchmark stopped due to low available memory")
            yield row
    idx.index_many(old,"B",60000)
    idx.index_many(index(background(size),"B"),"B",60000)
    idx.index_many(new,"B",60000)
    first,last=work_pool()
    idx.index_many([first],"C",60000,trusted=True)
    idx.index_many(index(background(3*size//20,"C"),"C"),"C",60000,trusted=True)
    last[0]["at"]=50016
    idx.index_many([last],"C",60000,trusted=True)
    db.run("PRAGMA wal_checkpoint(TRUNCATE)")
    results=dict(index_seconds=round(time.perf_counter()-seconds,2),
                 rows=db.run("SELECT count(*) FROM archive").fetchone()[0],
                 database_bytes=path.stat().st_size,
                 idle_ms=timed_read(box,rounds))
    results["busy_ms"],results["background_queries"]=concurrent_read(idx.enc,path,box,rounds)
    targets["sound"]="cards"
    def check(label,target):
        match=idx.search(label)
        names=[rows[0]["episode"] for _,rows,_ in match.pool[1:]]
        return dict(outcome=match.reason,candidates=names,hit=target in names,
                    postings=match.posted,scored=match.reranked)
    results["development"]={label:check(label,goal) for label,goal in targets.items()}
    n=min(500,size)
    results["filler"]=dict(Counter(idx.search("fillerB"+str(i)).reason for i in range(size-n,size)))
    a,b,c=fresh()
    idx.index_many(a+b+c,"B",60000)
    results["additional"]={q[0]["episode"]:check(q[0]["episode"],goal[0]["episode"])
                           for goal,q in zip(a,b)}
    results["quiet"]=dict(Counter(idx.search(q[0]["episode"]).reason for q in c))
    return results


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--encoder",default="work/bge-zh")
    ap.add_argument("--size",default=20000,type=int)
    ap.add_argument("--rounds",default=5000,type=int)
    ap.add_argument("--scratch",default="work")
    args=ap.parse_args()
    if not 1<=args.size<=45000 or not 100<=args.rounds<=100000:
        ap.error("supported size 1..45000 and rounds 100..100000")
    if not room_for_work():
        ap.error("insufficient available memory")
    enc=Encoder(args.encoder)
    with tempfile.TemporaryDirectory(dir=args.scratch) as temp:
        p=Path(temp)/"synthetic.sqlite"
        db=Archive("fiction",p)
        box=Inbox(p,"fiction")
        try:
            print(json.dumps(trial(db,Index(db,enc),box,args.size,args.rounds,p),indent=2))
        finally:
            box.close()
            db.db.close()


if __name__=="__main__":
    main()
