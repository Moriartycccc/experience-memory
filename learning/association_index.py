"""Bounded local retrieval. Embeddings and original text are private archive data."""
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re

from .engine import opaque
from .episodes import prepare, NO_PROFILE
from .links import _normal, LinkStore
from spec.reference import require, encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS archive (
 id INTEGER PRIMARY KEY AUTOINCREMENT, root TEXT UNIQUE NOT NULL,
 digest TEXT NOT NULL, family TEXT NOT NULL CHECK(family IN ('B','C')),
 occurred INTEGER NOT NULL, content TEXT NOT NULL, vector BLOB NOT NULL,
 fingerprint TEXT NOT NULL, UNIQUE(family,fingerprint)
) STRICT;
CREATE TABLE IF NOT EXISTS buckets (
 token INTEGER NOT NULL, doc INTEGER NOT NULL REFERENCES archive(id) ON DELETE CASCADE,
 PRIMARY KEY(token,doc)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS delete_buckets ON buckets(doc);
CREATE TABLE IF NOT EXISTS archive_erased(root TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS archive_format(version TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS inbox (
 anchor INTEGER PRIMARY KEY REFERENCES archive(id) ON DELETE CASCADE,
 revision INTEGER NOT NULL REFERENCES revision(id),
 available INTEGER NOT NULL, expires INTEGER NOT NULL, consumed INTEGER
) STRICT;
CREATE TABLE IF NOT EXISTS review_log (
 anchor INTEGER PRIMARY KEY REFERENCES archive(id) ON DELETE CASCADE,
 started INTEGER NOT NULL, status TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS review_window ON review_log(started);
CREATE TABLE IF NOT EXISTS sampled (
 doc INTEGER PRIMARY KEY REFERENCES archive(id) ON DELETE CASCADE, last_review INTEGER NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS frames (
 doc INTEGER PRIMARY KEY REFERENCES archive(id) ON DELETE CASCADE, started INTEGER NOT NULL, vector BLOB
) STRICT;
CREATE INDEX IF NOT EXISTS frame_window ON frames(started);
CREATE TABLE IF NOT EXISTS decision_attempts (
 doc INTEGER PRIMARY KEY REFERENCES frames(doc) ON DELETE CASCADE
) STRICT;
CREATE TABLE IF NOT EXISTS decisions (
 doc INTEGER PRIMARY KEY REFERENCES frames(doc) ON DELETE CASCADE,
 vectors BLOB NOT NULL CHECK(length(vectors)=3072)
) STRICT;
CREATE TABLE IF NOT EXISTS scan_cursor (
 family TEXT PRIMARY KEY, last_doc INTEGER NOT NULL, ceiling INTEGER NOT NULL,
 newest INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE INDEX IF NOT EXISTS archive_by_family ON archive(family,id);
CREATE TABLE IF NOT EXISTS display_limit (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), next_at INTEGER NOT NULL
) STRICT;
"""

# Exclude routine, transient, or proxy requests before any query goes to a generator.
SKIP = re.compile(r"别记|不要记录|临时(?:要求|指令|安排一下|帮我)|仅这次|替同事|代购|代办|转述|请勿|不要联想|别联想|不要分析")
SIGNAL = re.compile(r"先.{1,26}再|喜欢|不想|但|却|因为|而是|反而|反倒|更|后来|宁愿|发现|只要|才|不想|希望|选择|喜欢|更愿|对比|为了|"
                    r"\b(?:prefer|instead|rather|because|actually|but)\b",re.I)
MAX_CANDIDATES = 192
MAX_POOL = 3
VERSION = "bge-zh-q8/planes12x8/grams64/2"


def text_of(rows):
    return " ".join(r["text"] for r in rows if r["role"]!="assistant")


def eligible(rows, family):
    text=text_of(rows)
    if SKIP.search(text) or len(_normal(text))<12:
        return False
    if family=="C":
        return any(r["role"]=="check" for r in rows)
    # A cause word, or "I noticed", alone is not a durable choice.
    preference = re.search(r"更想|更愿|喜欢|宁愿|希望|宁可|不想|习惯|我选|我会|我想|"
                           r"prefer|rather|instead",text,re.I)
    if re.search(r"我想知道|(?:几[点号个]|多少).{0,16}[?？]$",text):
        return False
    contrast = len(_normal(text))>=23 and SIGNAL.search(text)
    return bool(preference or contrast) and not NO_PROFILE.search(text)


def grams(text):
    # Deterministic sample, including the start and end of each clause.
    words=re.findall(r"[\u3400-\u9fff]+|[a-zA-Z]{3,}",text.lower())
    choices=[]
    for word in words:
        if word.isascii():
            choices.append(word)
        elif len(word)>1:
            choices.extend([word[:2],word[-2:]])
    for word in words:
        if not word.isascii():
            choices.extend(word[i:i+2] for i in range(1,len(word)-1))
    return list(dict.fromkeys(choices))[:64]


def key_id(kind, text):
    return 10000+int(opaque(kind,text)[:14],16)


def indexed_text(rows):
    # Include the end of long episodes, where a correction often appears.
    t=text_of(rows)
    return t if len(t)<=170 else t[:75]+" … "+t[-92:]


@dataclass
class Search:
    pool: list
    posted: int = 0
    reranked: int = 0
    reason: str = "quiet"


class Archive(LinkStore):
    def __init__(self, workspace, path=":memory:"):
        super().__init__(workspace,path)
        self.run("PRAGMA journal_mode=WAL")
        self.run("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.run("INSERT OR IGNORE INTO archive_format SELECT ? WHERE NOT EXISTS "
                 "(SELECT 1 FROM archive_format)", (VERSION,))
        require(self.run("SELECT version FROM archive_format").fetchone()[0]==VERSION,
                "index format mismatch")


class Index:
    """One background connection, one stable embedding format. No model in the UI reader."""
    def __init__(self,db,encoder):
        import numpy as np
        self.db,self.enc,self.np=db,encoder,np
        self.probes=np.random.default_rng(405).standard_normal((12,8,512)).astype("float32")
        self.center=encoder.index.mean(axis=0)
        self.projected=self.np.einsum("ijk,k->ij",self.probes[6:],self.center*.80)

    def codes(self, vec, query=False):
        scores=self.np.einsum("ijk,k->ij", self.probes,vec)
        scores[6:]-=self.projected
        words=((scores>0)*(1<<self.np.arange(8))).sum(axis=1)
        for i,val in enumerate(words):
            yield i*256+int(val)
            if query:
                for bit in self.np.argsort(abs(scores[i]))[:2]:
                    yield i*256+(int(val)^(1<<int(bit)))

    def index_many(self, groups, family, now, *, trusted=False, batch=32):
        require(family in ("B","C") and 1<=batch<=128,"invalid indexing options")
        staged=[]
        stats=Counter()
        for rows in groups:
            ep=prepare(rows,now,verified=trusted)
            if family=="B" and any(x["role"]=="check" for x in rows):
                raise ValueError("mixed sources")
            if family=="C":
                require(trusted and all(r["role"]=="check" for r in rows),"unverified check")
            if not text_of(rows).strip() or SKIP.search(text_of(rows)) or (
                    family=="B" and NO_PROFILE.search(text_of(rows))):
                stats["excluded"]+=1
                continue
            prior=self.db.run("SELECT digest,family FROM archive WHERE root=?",(ep.root,)).fetchone()
            if prior:
                require(prior["digest"]==ep.digest and prior["family"]==family,"source was edited")
                stats["duplicate"]+=1
                continue
            minimal=[{k:r[k] for k in ("id","episode","role","at","text")} for r in rows]
            staged.append((ep,minimal))
            if len(staged)>=batch:
                stats.update(self._flush(staged,family))
                staged=[]
        if staged:
            stats.update(self._flush(staged,family))
        return dict(stats)

    def _flush(self, staged, family):
        vecs=self.enc.embed([indexed_text(r) for _,r in staged])
        stats=Counter()
        self.db.run("BEGIN IMMEDIATE")
        try:
            for (ep,rows),vec in zip(staged,vecs,strict=True):
                if self.db.run("""SELECT 1 FROM archive_erased WHERE root=? UNION ALL
                     SELECT 1 FROM event WHERE root=? AND erased IS NOT NULL LIMIT 1""",
                     (ep.root,ep.root)).fetchone():
                    stats["erased"]+=1
                    continue
                sig=opaque("original",_normal(text_of(rows)))
                cursor=self.db.run("""INSERT OR IGNORE INTO archive
                    (root,digest,family,occurred,content,vector,fingerprint) VALUES (?,?,?,?,?,?,?)""",
                    (ep.root,ep.digest,family,ep.at,encode(rows),vec.astype("<f2").tobytes(),sig))
                if not cursor.rowcount:
                    old=self.db.run("SELECT digest,family FROM archive WHERE root=?",(ep.root,)).fetchone()
                    require(not old or (old[0]==ep.digest and old[1]==family),"changed source")
                    stats["duplicate"]+=1
                    continue
                tokens=set(self.codes(vec)) | {key_id(family,g) for g in grams(text_of(rows))}
                self.db.db.executemany("INSERT INTO buckets VALUES (?,?)",
                                       [(t,cursor.lastrowid) for t in tokens])
                stats["indexed"]+=1
            self.db.run("COMMIT")
        except Exception:
            self.db.run("ROLLBACK")
            raise
        return stats

    def lookup(self, episode_id):
        return self.db.run("SELECT * FROM archive WHERE root=?",(opaque("episode",episode_id),)).fetchone()

    def rarity(self,rows,family):
        tokens=[key_id(family,g) for g in grams(text_of(rows))]
        if not tokens:
            return 0
        rare=sum(not self.db.run("SELECT 1 FROM buckets WHERE token=? LIMIT 1 OFFSET 12",(token,)).fetchone()
                 for token in tokens)
        return rare/len(tokens)

    def search(self, episode_id, *, _trace=None):
        """Optional offline diagnostics receive document IDs only, never target labels."""
        if _trace is not None:
            _trace.clear()
        anchor=self.lookup(episode_id)
        if not anchor:
            return Search([],reason="missing")
        family=anchor["family"]
        query=json.loads(anchor["content"])
        if not eligible(query,family):
            return Search([],reason="low_signal")
        if self.rarity(query,family)<.12:
            return Search([],reason="routine")
        result=self._original(anchor, query, family, _trace)
        if family=="B":
            from .decisions import merge
            return merge(self, anchor, query, result)
        return result

    def _original(self, anchor, query, family, _trace):
        vec=self.np.frombuffer(anchor["vector"],dtype="<f2").astype("float32")
        hits=Counter()
        tokens=list(self.codes(vec,True))+[key_id(family,g) for g in grams(text_of(query))]
        visited=0
        for t in tokens:
            posting=set()
            # Two ends of a posting list so old examples can still surface.
            for order in ("ASC","DESC"):
                ids=self.db.run("SELECT doc FROM buckets WHERE token=? ORDER BY doc "+order+" LIMIT 16",(t,))
                for (doc,) in ids:
                    visited+=1
                    if doc!=anchor["id"]:
                        posting.add(doc)
            # Common words remain weak signals. A rare shared phrase is a
            # bridge only when the semantic check also supports it.
            weight=1 if t<10000 else (8 if len(posting)<=8 else 2)
            for doc in posting:
                hits[doc]+=weight
        from .frames import nearby
        concepts,extra=nearby(self,anchor)
        concepts.pop(anchor["id"],None)
        visited+=extra
        for d,score in concepts.items():
            if score>=.50:
                hits[d]+=int(20*score)
        ids=[d for d,_ in hits.most_common(MAX_CANDIDATES)]
        if _trace is not None:
            _trace["posted"]=set(hits)
            _trace["shortlisted"]=set(ids)
        if not ids:
            return Search([],visited,reason="no_hit")
        filtered=self.db.run("SELECT id,vector FROM archive WHERE family=? AND occurred<? AND id IN ("+
                             ",".join("?" for _ in ids)+")",(family,query[0]["at"],*ids)).fetchall()
        if _trace is not None:
            _trace["prior"]={r["id"] for r in filtered}
        if not filtered:
            return Search([],visited,reason="no_prior")
        vectors=self.np.frombuffer(b"".join(r["vector"] for r in filtered),dtype="<f2").reshape(-1,512)
        scores=self.np.einsum("ij,j->i",vectors.astype("float32"),vec)
        ranked=sorted([(float(s)+min(hits[d["id"]],12)*.008 + max(0,concepts.get(d["id"],0)-.5)*1.10,float(s),d["id"])
                       for d,s in zip(filtered,scores)],reverse=True)
        pool=[(anchor["id"],query,1.0)]
        length=sum(len(r["text"]) for r in query)
        if sum(s>.82 for s in scores)>=5:
            return Search([],visited,len(filtered),"routine")
        if _trace is not None:
            _trace["ranked"]={d for _,_,d in ranked[:48]}
            _trace["similar"]=set()
        choices=[]
        for base,similarity,doc in ranked[:48]:
            if similarity<.42 and concepts.get(doc,0)<.68:
                continue
            if _trace is not None:
                _trace["similar"].add(doc)
            r=self.db.run("SELECT content FROM archive WHERE id=?",(doc,)).fetchone()
            if r is None:
                continue
            rows=json.loads(r[0])
            if not (SIGNAL.search(text_of(rows)) or family=="C"):
                continue
            text=_normal(text_of(rows))
            # Downrank boilerplate: how much of this history is very common?
            novelty=self.rarity(rows,family)
            score=base+.23*novelty
            choices.append((score,doc,rows,similarity,text))
        if _trace is not None:
            _trace["signal"]={d for _,d,*_ in choices}
            _trace["duplicate"]=set()
            _trace["too_long"]=set()
        for score,doc,rows,similarity,text in sorted(choices,reverse=True):
            if score<.735:
                continue
            if any(SequenceMatcher(None,text,_normal(text_of(other)),autojunk=False).ratio()>.88
                   for _,other,_ in pool):
                if _trace is not None:
                    _trace["duplicate"].add(doc)
                continue
            size=sum(len(r["text"]) for r in rows)
            if length+size>3000:
                if _trace is not None:
                    _trace["too_long"].add(doc)
                continue
            pool.append((doc,rows,round(similarity,4)))
            length+=size
            if len(pool)>=MAX_POOL:
                break
        if len(pool)<2:
            return Search([],visited,len(filtered),"weak")
        return Search(pool,visited,len(filtered),"ready")
