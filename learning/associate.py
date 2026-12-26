"""Idle-only association scheduler and bounded, opt-in handoff for host applications."""
import json
import queue
import sqlite3
import threading
import time

from .association_index import Archive, Index, eligible
from .capacity import room_for_work
from .engine import opaque
from .links import discover, link_key
from .frames import enrich
from .decisions import common_problem, shortlist
from .local_model import GenerationError
from spec.reference import require


def _reserve(db, ids, now):
    """Persist attempts before inference. Multiple workers share one rate limit."""
    db.run("BEGIN IMMEDIATE")
    try:
        if db.run("SELECT 1 FROM review_log WHERE anchor=?",(ids[0],)).fetchone():
            return "already_processed"
        if db.run("SELECT 1 FROM display_limit WHERE next_at>?",(now,)).fetchone():
            return "cooldown"
        if db.run("SELECT 1 FROM review_log WHERE started>? LIMIT 1 OFFSET 2",(now-3600,)).fetchone():
            return "hourly_limit"
        for doc in ids:
            if not db.run("SELECT 1 FROM archive WHERE id=?",(doc,)).fetchone():
                return "stale"
            if db.run("SELECT 1 FROM sampled WHERE doc=? AND last_review>?",(doc,now-86400)).fetchone():
                return "recent_source"
        db.run("INSERT INTO review_log VALUES (?,?,'reserved')",(ids[0],now))
        db.db.executemany("INSERT OR REPLACE INTO sampled VALUES (?,?)",[(i,now) for i in ids])
        db.run("COMMIT")
    finally:
        if db.db.in_transaction:
            db.run("ROLLBACK")
    return "reserved"


def consider(index, episode_id, model, *, mode="explore", clock=time.time, idle=lambda:True, decisions=False):
    """Run on a separate thread or process only. Never invoked by Inbox.take."""
    if mode!="explore":
        return "quiet"
    if not idle():
        return "busy"
    db=index.db
    anchor=index.lookup(episode_id)
    if not anchor:
        return "missing"
    now=int(clock())
    if db.run("SELECT 1 FROM review_log WHERE anchor=?",(anchor["id"],)).fetchone():
        return "already_processed"
    if db.run("SELECT 1 FROM display_limit WHERE next_at>?",(now,)).fetchone():
        return "cooldown"
    if db.run("SELECT 1 FROM review_log WHERE started>? LIMIT 1 OFFSET 2",(now-3600,)).fetchone():
        return "hourly_limit"
    result=index.search(episode_id)
    if result.reason!="ready":
        return result.reason
    decisions = decisions or bool(db.run("SELECT 1 FROM decision_attempts WHERE doc=?",
                                           (anchor["id"],)).fetchone())
    pool = shortlist(index,result.pool) if decisions else result.pool
    if not pool:
        return "ungrounded"
    ids=[d for d,_,_ in pool]
    status=_reserve(db,ids,now)
    if status!="reserved":
        return status
    track=opaque("association",anchor["root"])
    k=link_key(track,anchor["family"])

    def guarded(*args):
        if not idle() or int(clock())-now>120:
            raise GenerationError("no longer idle")
        return model(*args)

    status="interrupted"
    try:
        groups = [g for _,g,_ in pool]
        if decisions and not common_problem(groups,guarded):
            status="different_or_unclear"
            return status
        decision=discover(db,k,groups,now,guarded,
                          trusted=anchor["family"]=="C",required_index=0)
        status=decision
        if decision=="proposed":
            current=db.current(k)
            end=int(clock())
            if current["state"]!="live" or not idle() or end-now>120:
                status="not_published"
            else:
                # Head is checked again on consumption. No cached copy of the hypothesis.
                db.run("INSERT INTO inbox VALUES (?,?,?,?,NULL)",
                       (anchor["id"],current["id"],end,end+900))
                status="ready"
        return status
    except (ValueError, sqlite3.IntegrityError):
        status="stale"
        return status
    except GenerationError:
        status="model_unavailable"
        return status
    finally:
        db.run("UPDATE review_log SET status=? WHERE anchor=?",(status,anchor["id"]))


class Background:
    """One worker per authorized workspace. Queue IDs or opted-in completed snapshots.

    The host indexes approved completed episodes separately. It can signal busy()
    while the main model is responding, and available() when idle again.
    """
    def __init__(self, path, workspace, encoder_factory, model, capacity=8, *, resources=room_for_work, abstractions=False, decisions=False):
        require(1<=capacity<=64,"invalid queue bound")
        self.resources=resources
        require(not (abstractions and decisions),"choose one index method")
        self.abstractions=abstractions
        self.decisions=decisions
        self._queue=queue.Queue(maxsize=capacity)
        self._stop=threading.Event()
        self._available=threading.Event()
        self._available.set()
        self._thread=threading.Thread(target=self._loop,args=(path,workspace,encoder_factory,model),
                                      name="memory-discovery",daemon=True)
        self.last="starting"
        self._thread.start()

    def submit_completed(self, rows, *, mode="execute"):
        """Enqueue only an explicitly authorized, already completed conversation."""
        if mode!="explore" or not isinstance(rows,(tuple,list)) or not 1<=len(rows)<=32:
            return False
        if not all(isinstance(r,dict) and isinstance(r.get("text"),str) for r in rows):
            return False
        if sum(len(r["text"]) for r in rows)>3000:
            return False
        return self._offer(rows[0].get("episode"),mode,tuple(dict(r) for r in rows))

    def submit(self, episode_id, *, mode="execute"):
        return self._offer(episode_id,mode,None)

    def _offer(self,episode_id,mode,rows):
        if (mode!="explore" or not isinstance(episode_id,str) or not 0<len(episode_id)<=256
                or self._stop.is_set() or not self._thread.is_alive()):
            return False
        try:
            self._queue.put_nowait((episode_id,time.monotonic(),rows))
            return True
        except queue.Full:
            return False

    def busy(self):
        self._available.clear()

    def available(self):
        self._available.set()

    def _idle(self):
        return self._available.is_set() and not self._stop.is_set() and self.resources()

    def _loop(self,path,workspace,encoder_factory,model):
        db=None
        try:
            db=Archive(workspace,path)
            idx=None
            self.last="idle"
            while not self._stop.is_set():
                try:
                    episode,enqueued,rows=self._queue.get(timeout=.2)
                except queue.Empty:
                    continue
                try:
                    self._available.wait(30)
                    if time.monotonic()-enqueued>30 or not self._idle():
                        self.last="deferred"
                        continue
                    if idx is None:
                        idx=Index(db,encoder_factory())
                    if rows is not None:
                        idx.index_many([rows],"B",int(time.time()))
                    if self.abstractions or self.decisions:
                        enrich(idx,episode,model,idle=self._idle,decisions=self.decisions)
                    self.last=consider(idx,episode,model,idle=self._idle,decisions=self.decisions)
                except (sqlite3.Error,ValueError,GenerationError):
                    self.last="skipped"
                finally:
                    self._queue.task_done()
        except Exception:
            self.last="unavailable"
        finally:
            if db:
                db.db.close()

    def close(self, timeout=1.0):
        self._stop.set()
        self._available.set()
        self._thread.join(timeout)
        return not self._thread.is_alive()



def sweep(index, family, model, *, max_rows=24, clock=time.time, idle=room_for_work, abstractions=False, decisions=False):
    """Visit a page of unexamined history newest first. At most one review per run.

    Cursor is durable and has a fixed ceiling so new arrivals cannot starve older records.
    """
    require(not decisions or (family=="B" and not abstractions),"invalid decision mode")
    require(1 <= max_rows <= 64 and family in ("B","C"), "invalid page")
    db=index.db
    visited=0
    for _ in range(max_rows):
        if not idle():
            return "busy",visited
        now=int(clock())
        if db.run("SELECT 1 FROM display_limit WHERE next_at>?",(now,)).fetchone():
            return "cooldown",visited
        if db.run("SELECT 1 FROM review_log WHERE started>? LIMIT 1 OFFSET 2",(now-3600,)).fetchone():
            return "hourly_limit",visited
        db.run("BEGIN IMMEDIATE")
        try:
            db.run("INSERT OR IGNORE INTO scan_cursor VALUES (?,0,0,0)",(family,))
            pos=db.run("SELECT * FROM scan_cursor WHERE family=?",(family,)).fetchone()
            floor,ceil,upper=pos["last_doc"],pos["ceiling"],pos["newest"]
            if not ceil:
                high=db.run("SELECT MAX(id) FROM archive WHERE family=?",(family,)).fetchone()[0] or 0
                if high<=floor:
                    return "complete",visited
                ceil=upper=high
            row=db.run("""SELECT id,content FROM archive WHERE family=? AND id>? AND id<=?
                     ORDER BY id DESC LIMIT 1""",(family,floor,upper)).fetchone()
            if not row:
                db.run("UPDATE scan_cursor SET last_doc=?,ceiling=0,newest=0 WHERE family=?",
                       (ceil,family))
            else:
                db.run("UPDATE scan_cursor SET ceiling=?,newest=? WHERE family=?",
                       (ceil,row["id"]-1,family))
            db.run("COMMIT")
        finally:
            if db.db.in_transaction:
                db.run("ROLLBACK")
        if not row:
            return "batch_complete",visited
        visited+=1
        records=json.loads(row["content"])
        if not eligible(records,family):
            continue
        if abstractions or decisions:
            enrich(index,records[0]["episode"],model,clock=clock,idle=idle,decisions=decisions)
        status=consider(index,records[0]["episode"],model,clock=clock,idle=idle,decisions=decisions)
        if status not in ("recent_source","already_processed","missing","no_prior","low_signal",
                          "duplicate","routine","no_hit","weak","ungrounded"):
            return status,visited
    return "page_complete",visited
