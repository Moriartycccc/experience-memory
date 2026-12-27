"""Executable design, not a daemon. Only trusted, normalized inputs. Python 3.11+."""
import json
import sqlite3
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
ACTOR = dict(statement="user", resolve="user", reject="user", pause="user",
             failure="tool", choice="user", check="tool", idea="model",
             useful="user", unhelpful="user", seen="tool", used="tool",
             quote="material", output="model")
CONTROL = {"statement", "resolve", "reject", "pause", "failure"}
HYPOTHESIS_TTL = 30 * 86400


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def key(family, subject, facet, **context):
    """Contexts are exact, normalized sets of constraints, not free-form prompts."""
    require(family in ("B", "C") and subject and facet, "incomplete key")
    require(all(isinstance(v, str) and v for v in context.values()), "bad context")
    if family == "C":
        require({"goal", "artifact", "environment"} <= context.keys(), "method missing conditions")
    return family, subject, facet, encode(context)


def valid_value(k, value):
    if k[0] == "C":
        require(isinstance(value, dict) and all(isinstance(value.get(x), str)
                and value[x].strip() for x in ("step", "verify", "except")), "incomplete method")
    else:
        require(isinstance(value, str) and value.strip(), "empty claim")


class Store:
    def __init__(self, workspace, path=":memory:"):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.run = self.db.execute
        require(self.run("PRAGMA user_version").fetchone()[0] in (0, 2), "unknown schema")
        self.db.executescript(SCHEMA.read_text(encoding="utf8"))
        self.run("INSERT OR IGNORE INTO space(singleton,workspace) VALUES (1,?)", (workspace,))
        if self.run("SELECT workspace FROM space").fetchone()[0] != workspace:
            self.db.close()
            raise ValueError("workspace mismatch")

    @property
    def epoch(self):
        return self.run("SELECT epoch FROM space").fetchone()[0]

    def _slot(self, k):
        require(k == key(*k[:3], **json.loads(k[3])), "noncanonical key")
        self.run("INSERT OR IGNORE INTO slot(family,subject,facet,context) VALUES (?,?,?,?)", k)
        return self.run("SELECT id FROM slot WHERE (family,subject,facet,context)=(?,?,?,?)", k).fetchone()[0]

    def _head(self, sid):
        return self.run("SELECT * FROM head WHERE slot=?", (sid,)).fetchone()

    def apply(self, request, expected, now, op, **args):
        """A request id identifies exactly one immutable operation. Never reuse for other input."""
        return self.batch(request, expected, now, [(op, args)])[0]

    def batch(self, request, expected, now, operations):
        """Atomically ingest a fragment and its inferences. Each step has its own revision epoch."""
        require(request and isinstance(now, int) and operations, "missing request, clock or actions")
        ids = [request] + [f"{request}/{i}" for i in range(1, len(operations))]
        self.run("BEGIN IMMEDIATE")
        try:
            saved = [self.run("SELECT result FROM receipt WHERE request=?", (i,)).fetchone()
                     for i in ids]
            if any(saved):
                require(all(saved), "partial receipt")
                self.run("COMMIT")
                return [json.loads(x[0]) for x in saved]
            require(expected == self.epoch, "stale snapshot")
            results = []
            for command_id, (op, args) in zip(ids, operations):
                self.run("UPDATE space SET epoch=epoch+1")
                fn = self._operation(op)
                result = {"epoch": self.epoch, "status": fn(now, **args)}
                self.run("INSERT INTO receipt VALUES (?,?,?,?)",
                         (command_id, self.epoch, now, encode(result)))
                results.append(result)
            self.run("COMMIT")
            return results
        except Exception:
            if self.db.in_transaction:
                self.run("ROLLBACK")
            raise

    def _operation(self, op):
        return {"event": self._event, "infer": self._infer, "forget": self._forget,
                "draft": self._draft, "invalidate_draft": self._invalidate_draft}[op]

    def _write(self, sid, since, state, cause, *, grade=None, payload=None, until=None,
               support=(), counter=(), control=(), parents=()):
        rev = self.run("""INSERT INTO revision(slot,epoch,since,until_at,state,grade,cause,payload)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (sid, self.epoch, since, until, state, grade, cause,
                        encode(payload) if payload is not None else None)).lastrowid
        for label, ids in (("support", support), ("counter", counter), ("control", control)):
            self.db.executemany("INSERT INTO evidence VALUES(?,?,?)", [(rev, x, label) for x in ids])
        self.db.executemany("INSERT INTO dependency VALUES(?,?)", [(rev, x) for x in parents])
        return rev

    def _change(self, sid, since, state, cause, **kwargs):
        old = self._head(sid)
        if old:
            downstream = self.run("""WITH RECURSIVE affected(id) AS (
              SELECT child FROM dependency WHERE parent=?
              UNION SELECT d.child FROM dependency d JOIN affected a ON d.parent=a.id)
              SELECT h.* FROM head h JOIN affected a ON h.id=a.id WHERE h.state='live'""",
              (old["id"],)).fetchall()
            for h in downstream:
                self._write(h["slot"], max(since, h["since"]), "invalid", "parent_changed")
        self._write(sid, since, state, cause, **kwargs)
        return state

    def _get(self, eid):
        row = self.run("SELECT * FROM event WHERE id=? AND erased IS NULL", (eid,)).fetchone()
        require(row, "missing or erased event")
        return row

    def _event(self, now, *, eid, root, actor, role, happened, effective=None, k=None,
               value=None, target=None, excerpt="", until=None, beneficiary=None):
        at = happened if effective is None else effective
        require(eid and root and actor == ACTOR.get(role) and role in ACTOR, "untrusted role")
        require(isinstance(at, int) and isinstance(happened, int) and max(at, happened) <= now,
                "future or unknown time")
        require(not self.run("SELECT 1 FROM event WHERE root=? AND erased IS NOT NULL",
                             (root,)).fetchone(), "erased root")
        if self.run("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive_erased'").fetchone():
            require(not self.run("SELECT 1 FROM archive_erased WHERE root=?",(root,)).fetchone(),
                    "erased archive root")
        if role in ("useful", "unhelpful", "seen", "used"):
            require(target and self._get(target)["role"] in ("idea", "check", "statement"),
                    "invalid feedback target")
        else:
            require(target is None, "unexpected target")
        sid = self._slot(k) if k else None
        if role in CONTROL or role in ("choice", "check"):
            require(sid, "missing decision")
        if role in ("statement", "resolve", "failure", "check"):
            valid_value(k, value)
        if role in ("check", "failure"):
            require(k[0] == "C", "check requires method")
        if role == "choice":
            require(k[0] == "B" and value, "choice missing observation")
            require(beneficiary == k[1], "do not attribute a proxy choice to the user")
        require(until is None or (role in ("statement","resolve") and until > now), "invalid expiry")
        body = encode(dict(slot=sid, value=value, excerpt=excerpt, beneficiary=beneficiary))
        self.run("""INSERT INTO event VALUES (?,?,?,?,?,?,?,?,?,?,NULL)""",
                 (eid, root, actor, role, happened, at, now, self.epoch, target, body))
        if role not in CONTROL:
            return "recorded"
        old = self._head(sid)
        if old and at < old["since"]:
            return "history_only"
        if old and old["state"] == "erased" and role != "resolve":
            return "needs_resolution"
        if role == "failure":
            if not old or old["state"] != "live" or json.loads(old["payload"])["value"] != value:
                return "unmatched_failure"
        if role in ("reject", "pause", "failure"):
            state = "blocked" if role == "reject" else "disputed"
            if old and old["state"] == "blocked":
                state = "blocked"
            return self._change(sid, at, state, role, control=[eid])
        if old and role != "resolve":
            if old["state"] in ("blocked", "disputed", "erased"):
                return "needs_resolution"
            if old["state"] == "live" and old["since"] == at:
                if json.loads(old["payload"])["value"] != value:
                    return self._change(sid, at, "disputed", "same_time", counter=[eid])
        return self._change(sid, at, "live", role, grade="stated", payload={"value": value},
                            support=[eid], until=until)

    def _infer(self, now, *, k, value, support, reason, alternative, counter=(), parents=()):
        valid_value(k, value)
        require(not k[2].startswith(("episode.","link.")), "draft cannot be reinforced")
        sid = self._slot(k)
        old = self._head(sid)
        require(not old or (old["state"] in ("live","invalid") and old["grade"] != "stated"),
                "cannot override explicit or frozen state")
        require(support and reason.strip() and alternative.strip(), "missing basis or alternative")
        support, counter, parents = set(support), set(counter), set(parents)
        previous, prior_parents = set(), set()
        require(not support & counter, "ambiguous stance")
        if old and old["state"] == "invalid":
            # A parent changed. Rebuilding must account for its replacement.
            last = self.run("SELECT id FROM revision WHERE slot=? AND id<? ORDER BY id DESC LIMIT 1",
                            (sid, old["id"])).fetchone()
            prior_slots = {x[0] for x in self.run("""SELECT r.slot FROM dependency d JOIN
                           revision r ON r.id=d.parent WHERE d.child=?""", (last["id"],))}
            require(prior_slots and all(self._head(i)["id"] in parents for i in prior_slots),
                    "rebuild missing prior dependency")
        if old and old["state"] == "live":
            if json.loads(old["payload"])["value"] != value:
                require(k[0] == "B", "separate method versions or resolve explicitly")
                counter.update(support)
                support = {x[0] for x in self.run(
                    "SELECT event FROM evidence WHERE rev=? AND stance='support'", (old["id"],))}
            else:
                previous = {x[0] for x in self.run(
                    "SELECT event FROM evidence WHERE rev=? AND stance='support'", (old["id"],))}
                prior_parents = {x[0] for x in self.run(
                    "SELECT parent FROM dependency WHERE child=?", (old["id"],))}
                if old["until_at"] is not None and old["until_at"] <= now:
                    require(not prior_parents, "expired parent requires explicit review")
                    require(all(self._get(i)["effective"] >= old["until_at"] for i in support),
                            "expired evidence")
                else:
                    support.update(previous)
                    parents.update(prior_parents)
        require(not support & counter, "prior evidence cannot switch sides silently")
        # Expiry is local to a decision. Never impose a global age limit on
        # evidence. An early promotion means the old guess never actually expired.
        spent = {r[0] for r in self.run("""
            SELECT DISTINCT e.root FROM revision r JOIN evidence v ON v.rev=r.id
            JOIN event e ON e.id=v.event
            WHERE r.slot=? AND r.grade='hypothesis' AND r.until_at<=?
            AND NOT EXISTS (SELECT 1 FROM revision n JOIN receipt t ON t.epoch=n.epoch
                 WHERE n.slot=r.slot AND n.epoch>r.epoch AND t.processed<r.until_at)
        """,(sid,now))}
        require(not any(self._get(x)["root"] in spent for x in support - previous),
                "expired evidence")
        rows = [self._get(x) for x in support | counter]
        for row in rows:
            body = json.loads(row["body"])
            require(body["slot"] == sid, "wrong decision")
            if k[0] == "B":
                require(row["role"] == "choice", "not a first-hand choice")
            else:
                require(row["role"] in ("check","failure") and body["value"] == value,
                        "method or check mismatch")
                require(row["role"] == "check" or row["id"] in counter, "failure is not support")
        if k[0] == "C":
            # A failed first trial can precede creation of the method.
            for f in self.run("""SELECT id,body FROM event WHERE role='failure'
                         AND erased IS NULL AND json_extract(body,'$.slot')=?""", (sid,)):
                if json.loads(f["body"])["value"] == value:
                    counter.add(f["id"])
        since = max(self._get(e)["effective"] for e in support | counter)
        if old:
            since = max(old["since"], since)
        limits = []
        for pid in parents:
            p = self.run("SELECT * FROM head WHERE id=?", (pid,)).fetchone()
            require(p and p["slot"] != sid and p["state"] == "live" and p["grade"] != "hypothesis"
                    and not p["cause"].startswith("link.")
                    and (p["until_at"] is None or now < p["until_at"]), "invalid parent")
            require(not self.run("""WITH RECURSIVE inputs(id) AS (
                     SELECT ? UNION SELECT d.parent FROM dependency d JOIN inputs i ON d.child=i.id)
                     SELECT 1 FROM inputs i JOIN revision r ON r.id=i.id WHERE r.slot=?""",
                     (pid, sid)).fetchone(), "circular decision")
            since = max(since, p["since"])
            if p["until_at"] is not None:
                limits.append(p["until_at"])
        if counter:
            return self._change(sid, since, "disputed", "counter", support=support, counter=counter)
        if old and old["state"] == "live" and support == previous and parents == prior_parents:
            return "unchanged"
        roots = {r["root"] for r in rows}
        grade = "supported" if len(roots) >= 2 else "hypothesis"
        if grade == "hypothesis":
            # One clock per underlying episode. A replay cannot renew its lifetime.
            if old and old["grade"] == "hypothesis" and old["until_at"] > now:
                limits.append(old["until_at"])
            else:
                limits.append(now + HYPOTHESIS_TTL)
        require(not limits or min(limits) > now, "expired evidence")
        return self._change(sid, since, "live", "induction", grade=grade,
            payload=dict(value=value, reason=reason, alternative=alternative),
            until=min(limits,default=None), support=sorted(support), parents=sorted(parents))

    def _invalidate_draft(self, now, *, k):
        sid = self._slot(k)
        prior = self._head(sid)
        require(prior and prior["state"] == "live" and prior["cause"] == "episode"
                and prior["grade"] == "hypothesis", "not a live candidate")
        return self._change(sid, now, "invalid", "episode_updated")

    def _draft(self, now, *, k, source, fields):
        """An episode summary can never be an independent observation or tool check."""
        require(k[2].startswith("episode."), "reserved namespace")
        row = self._get(source)
        sid = self._slot(k)
        require(row["role"] == "idea" and row["actor"] == "model" and
                json.loads(row["body"])["slot"] == sid, "wrong draft source")
        prior = self._head(sid)
        require(not prior or (prior["state"] == "invalid" and
                prior["cause"] == "episode_updated"), "draft exists")
        require(set(fields) == {"situation","takeaway","because","alternative","limit","next","check"}
                and all(isinstance(v,str) and v.strip() for v in fields.values()), "bad draft")
        value = fields["takeaway"] if k[0] == "B" else {
            "step": fields["next"], "verify": fields["check"], "except": fields["limit"]}
        payload = {"value": value, "context": fields["situation"], "reason": fields["because"],
                   "alternative": fields["alternative"], "limit": fields["limit"],
                   "takeaway": fields["takeaway"], "next": fields["next"], "check": fields["check"]}
        return self._change(sid, row["effective"], "live", "episode", grade="hypothesis",
                            payload=payload, until=now+HYPOTHESIS_TTL, control=[source])

    def _forget(self, now, *, root):
        # Discovery indexes are optional. Invalidate them under the same transaction
        # even when deletion originates from an older client using this base class.
        archived=False
        if self.run("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive_erased'").fetchone():
            archived=bool(self.run("DELETE FROM archive WHERE root=?", (root,)).rowcount)
            self.run("INSERT OR IGNORE INTO archive_erased VALUES (?)", (root,))
        if self.run("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recollection'").fetchone():
            self.run("DELETE FROM cue WHERE doc IN (SELECT id FROM recollection WHERE source=?)",(root,))
            removed=self.run("UPDATE recollection SET excerpt=NULL,erased=1 WHERE source=? AND erased=0",(root,))
            archived=archived or bool(removed.rowcount)
        require(archived or self.run("SELECT 1 FROM event WHERE root=? AND erased IS NULL", (root,)).fetchone(),
                "unknown root")
        # Also erase reactions to removed objects, whatever their original root.
        self.run("""WITH RECURSIVE gone(id) AS (
              SELECT id FROM event WHERE root=?
              UNION SELECT e.id FROM event e JOIN gone g ON e.target=g.id)
              UPDATE event SET body=NULL,erased=? WHERE id IN gone AND erased IS NULL""",
              (root,self.epoch))
        affected = self.run("""WITH RECURSIVE dirty(id) AS (
              SELECT ev.rev FROM evidence ev JOIN event e ON e.id=ev.event WHERE e.erased=?
              UNION SELECT d.child FROM dependency d JOIN dirty ON d.parent=dirty.id)
              SELECT id FROM dirty""", (self.epoch,)).fetchall()
        for rev in affected:
            self.run("UPDATE revision SET state='erased',grade=NULL,payload=NULL WHERE id=?", (rev[0],))
        return "erased"

    def read(self, k, now, mode, *, overlay=None):
        """One exact decision. The caller chooses the mode, never the background model."""
        require(mode in ("execute","advise","explore","objective"), "bad mode")
        if mode == "objective":
            return None
        if k[2].startswith("link.") and mode == "execute":
            return None
        if overlay is not None:
            valid_value(k, overlay)
            return {"value": overlay, "grade": "this_turn"}
        r = self.run("""SELECT h.* FROM head h JOIN slot s ON s.id=h.slot
                      WHERE (s.family,s.subject,s.facet,s.context)=(?,?,?,?)
                      AND NOT EXISTS(SELECT 1 FROM muted WHERE slot=s.id)
                      AND h.state='live' AND h.since<=? AND (h.until_at IS NULL OR ?<h.until_at)""",
                      (*k, now, now)).fetchone()
        if not r:
            return None
        if r["grade"] == "hypothesis" and mode != "explore":
            return None
        if k[0] == "B" and mode == "execute" and r["grade"] != "stated":
            return None
        return dict(json.loads(r["payload"]), grade=r["grade"], revision=r["id"])

    def explain(self, rev):
        """Authorized local inspection only. No original text is emitted."""
        return [tuple(r) for r in self.run("""WITH RECURSIVE chain(id) AS (
                SELECT id FROM revision WHERE id=? AND state!='erased'
                UNION SELECT d.parent FROM dependency d JOIN chain c ON c.id=d.child)
                SELECT v.rev,v.stance,e.id,e.root,e.actor,e.role FROM chain c
                JOIN evidence v ON v.rev=c.id JOIN event e ON v.event=e.id
                WHERE e.erased IS NULL ORDER BY v.rev,e.id""",(rev,))]
