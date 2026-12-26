"""Model-free hot path for host applications. Use one Inbox per UI thread."""
from pathlib import Path
import json
import sqlite3
import time

from .engine import opaque


class Inbox:
    def __init__(self,path,workspace):
        self.db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=rw",uri=True,
                                timeout=0,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        try:
            if self.db.execute("SELECT workspace FROM space").fetchone()[0]!=workspace:
                raise ValueError("wrong workspace")
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def take(self,episode_id,*,mode="execute",now=None):
        """Fail quiet. No inference, vector search, waiting for a write lock, or fallback."""
        if mode!="explore":
            return None
        now=int(time.time()) if now is None else now
        try:
            doc=self.db.execute("""SELECT i.anchor FROM archive a JOIN inbox i ON i.anchor=a.id
                      WHERE a.root=? AND i.consumed IS NULL AND i.available<=? AND ?<i.expires""",
                      (opaque("episode",episode_id),now,now)).fetchone()
            if not doc:
                return None
            self.db.execute("BEGIN IMMEDIATE")
            row=self.db.execute("""SELECT r.payload,r.id,s.facet,i.anchor FROM inbox i
                JOIN revision r ON r.id=i.revision JOIN slot s ON s.id=r.slot
                WHERE i.anchor=? AND i.consumed IS NULL AND i.available<=? AND ?<i.expires
                AND r.state='live' AND r.until_at>? AND r.since<=?
                AND NOT EXISTS(SELECT 1 FROM revision n WHERE n.slot=r.slot AND n.epoch>r.epoch)
                AND NOT EXISTS(SELECT 1 FROM display_limit WHERE next_at>?)""",
                (doc[0],now,now,now,now,now)).fetchone()
            if row is None:
                self.db.execute("ROLLBACK")
                return None
            body=json.loads(row["payload"])
            item=dict(id=row["facet"],revision=row["id"],kind="hypothesis",track=opaque("association",opaque("episode",episode_id)),
                      suggestion=body["claim"],limit=body["limit"],alternative=body["rival"])
            self.db.execute("UPDATE inbox SET consumed=? WHERE anchor=?",(now,row["anchor"]))
            self.db.execute("INSERT OR REPLACE INTO display_limit VALUES (1,?)",(now+21600,))
            self.db.execute("COMMIT")
            return item
        except (sqlite3.OperationalError,KeyError,ValueError):
            if self.db.in_transaction:
                self.db.rollback()
            return None
