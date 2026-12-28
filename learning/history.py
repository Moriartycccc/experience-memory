"""Explicit, local import of selected Codex session files. Never evaluate recorded commands."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import io
import json
import re
import sqlite3
import time
from functools import lru_cache

from .automatic import (extract, learn_work, normalize, remember, sensitive, BYPASS,
                        GUARD, verified_run)
from .context import snapshot
from .engine import opaque
from spec.reference import Store, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS recollection(
 id INTEGER PRIMARY KEY, source TEXT UNIQUE NOT NULL, occurred INTEGER NOT NULL,
 kind TEXT NOT NULL, excerpt TEXT, erased INTEGER NOT NULL DEFAULT 0,
 CHECK((excerpt IS NULL)=(erased=1))
) STRICT;
CREATE TABLE IF NOT EXISTS cue(
 term TEXT NOT NULL, doc INTEGER NOT NULL REFERENCES recollection(id) ON DELETE CASCADE,
 PRIMARY KEY(term,doc)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS cue_doc ON cue(doc);
"""
RECALL=re.compile(r"上次|之前|以前|还记得|聊过|说过|接着|接续|上回|当时|原先|继续")
NOISE=re.compile(r"^(?:#|<|\[|你是|以下是用户|上一 QQ|上一个 QQ|当前目录|这是一个|system|developer|assistant|user:|请阅读以下|收到的消息)",re.I)
EXCLUDE=re.compile(r"自杀|自残|裸|色情|性爱|性癖|性爱|NSFW|R-?18|自慰|强奸|癫痫|抑郁|躁郁|性欲|遗书|性行为|自伤|裸露|痛经|症状|精神科|想死|不想活|强暴|性侵|月经|裸照|强制性|自我伤害|人脸|密码|证件|出生日期|手机号|邮箱|地址|账户|银行卡|凭证|代理节点|订阅链接|学校名称|姓名|网盘链接|聊天记录如下|群号|身份证|护照",re.I)


def candidate(text):
    if not isinstance(text,str) or not 3<=len(text.strip())<=1200:
        return None
    plain=normalize(text)
    if (NOISE.search(plain) or sensitive(plain) or EXCLUDE.search(plain) or BYPASS.search(plain)
            or re.fullmatch(r"好的?|好吧|可以了?|谢谢你?|行吧|收到|继续吧?|好的好的|没事|再试试|没问题|知道了|先这样吧|[.。!！?？0-9 ]+",plain)):
        return None
    return text.strip()


def category(text):
    # A hint retains the speaker's exact wording and uncertainty. It is never a directive.
    if re.search(r"这次|就这次|临时|今天|这回|本次|假如|假设|转述|替别人|据说|台词|别人说|演示|示例|这句话|帮他|角色扮演",text):
        return "history"
    if re.search(r"我(?:自己|一直|平时|其实|个人|一般|还|可能|也许|好像|常常|希望|比较|很|最|更|一点都|现在|从来)*"
                 r"(?:不喜欢|喜欢|偏爱|偏好|想成为|想做|希望|在意|重视|习惯|讨厌|不希望|不想|在乎|更愿意|珍惜)|"
                 r"我觉得.{2,50}(?:更好|更自然|比.{1,18}好|更适合|更重要)",text):
        return "personal"
    if (re.search(r"(?:以后|下次|今后|往后|每次|平时).{0,22}(?:不要|不用|优先|先|记得|注意|尽量|需要|就用|都用|多用|都要|保留|都画|别再|别这样|直接)",text)
            or re.search(r"(?:这样|这么做|我发现|后来).{1,35}(?:才|避免|更快|有效|解决|省事|就行|通过)",text)):
        return "practice"
    return "history"


def store_excerpt(path,space,data,excerpt,now,*,queue=False):
    from .automatic import open_store
    src=opaque("turn-source",data["session_id"],data["turn_id"],data["prompt"])
    db=open_store(path,space)
    try:
        db.db.executescript(SCHEMA)
        if queue:
            from .insights import SQL
            db.db.executescript(SQL)
        db.run("BEGIN IMMEDIATE")
        save(db,src,now,excerpt)
        if queue:
            from .insights import VERSION
            db.run("""INSERT OR IGNORE INTO reflection_job(doc,version,status)
                      SELECT id,?,'pending' FROM recollection WHERE source=? AND erased=0""",(VERSION,src))
        db.run("COMMIT")
    finally:
        db.db.close()


def terms(text):
    words=re.findall(r"[一-鿿]+|[a-z]{3,}",RECALL.sub(" ",normalize(text).lower()))
    chars=[]
    for word in words:
        if word.isascii():
            chars.append(word)
        else:
            chars.extend(word[i:i+2] for i in range(len(word)-1))
    return list(dict.fromkeys(x for x in chars if x not in {
        "一下","你的","我的","我们","你们","帮我","看看","那个","这个","可以","什么","怎么","知道",
        "一下","让我","时候","应该","感觉","你说","你能","一个","现在","再说","能不","不能","关于",
        "我想","问题","好像","东西","能否","有关","继续","想起","有点","没有","所以","觉得","我说",
    }))[:256]


def save(db,source,at,text):
    if db.run("SELECT 1 FROM event WHERE root=? AND erased IS NOT NULL",(source,)).fetchone():
        return False
    cur=db.run("INSERT OR IGNORE INTO recollection(source,occurred,kind,excerpt) VALUES(?,?,?,?)",(source,at,category(text),text))
    if cur.rowcount:
        db.db.executemany("INSERT INTO cue VALUES(?,?)",[(opaque("cue",t),cur.lastrowid) for t in terms(text)])
    return bool(cur.rowcount)


def available(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='recollection' AND type='table'").fetchone()


def visible_history(db):
    mute=""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='muted'").fetchone():
        mute=" OR EXISTS(SELECT 1 FROM muted WHERE slot=old.slot)"
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reflection'").fetchone():
        guard=""" AND NOT EXISTS(SELECT 1 FROM reflection_job j WHERE j.doc=r.id AND j.status='restricted')
                   AND NOT EXISTS(SELECT 1 FROM reflection_pin p JOIN reflection f ON f.id=p.card
                    WHERE p.doc=r.id AND f.state IN ('muted','conflict','confirmed'))"""
    else:
        guard=""
    return guard+""" AND NOT EXISTS (SELECT 1 FROM event e JOIN evidence v ON v.event=e.id
              JOIN revision old ON old.id=v.rev JOIN head current ON current.slot=old.slot
              WHERE e.root=r.source AND (old.id!=current.id OR current.state!='live'"""+mute+"))"


def find(path,space,query,*,limit=5,hints=False,automatic=False):
    if not path.exists() or not query or len(query)>300:
        return []
    keys=[opaque("cue",t) for t in terms(query)][:48]
    if not keys:
        return []
    with snapshot(path,space) as db:
        if not available(db):
            return []
        restriction=" AND r.kind IN ('personal','practice')" if hints else ""
        if hints or automatic:
            restriction+=visible_history(db)
        sql="""SELECT r.id,r.occurred,r.kind,r.excerpt,count(*) AS hits FROM cue c
               JOIN recollection r ON r.id=c.doc WHERE r.erased=0 """+restriction+""" AND c.term IN ("""+",".join("?" for _ in keys)+""")
               GROUP BY r.id ORDER BY hits DESC,r.occurred DESC,r.id DESC LIMIT ?"""
        return [dict(row) for row in db.execute(sql,(*keys,limit))]


@lru_cache(maxsize=1)
def local_encoder():
    from .semantic import Encoder
    return Encoder(Path(__file__).resolve().parents[1]/"work"/"bge-zh")


def index_meanings(path,space):
    """Only index approved excerpts. No encoder is downloaded or loaded for normal chat."""
    from .capacity import room_for_work
    require(path.is_file() and room_for_work(),"missing index or low memory")
    with snapshot(path,space) as db:
        require(available(db),"no approved history")
    enc=local_encoder()
    store=Store(space,path)
    try:
        store.run("""CREATE TABLE IF NOT EXISTS meaning (
                doc INTEGER PRIMARY KEY REFERENCES recollection(id) ON DELETE CASCADE,
                vector BLOB NOT NULL CHECK(length(vector)=1024)) STRICT""")
        store.run("""CREATE TRIGGER IF NOT EXISTS clear_meaning AFTER UPDATE OF erased ON recollection
                WHEN NEW.erased=1 BEGIN DELETE FROM meaning WHERE doc=NEW.id; END""")
        count=0
        while room_for_work():
            batch=store.run("""SELECT id,excerpt FROM recollection r WHERE r.erased=0 AND
                 NOT EXISTS(SELECT 1 FROM meaning WHERE doc=r.id) ORDER BY r.id LIMIT 32""").fetchall()
            if not batch:
                break
            vectors=enc.embed([r["excerpt"] for r in batch])
            store.run("BEGIN IMMEDIATE")
            for row,v in zip(batch,vectors,strict=True):
                count+=store.run("""INSERT OR IGNORE INTO meaning(doc,vector)
                   SELECT id,? FROM recollection WHERE id=? AND erased=0 AND excerpt=?""",
                   (v.astype("<f2").tobytes(),row["id"],row["excerpt"])).rowcount
            store.run("COMMIT")
        return count
    finally:
        store.db.close()


def semantic_find(path,space,query,limit=5,*,automatic=False):
    from .capacity import room_for_work
    if not path.exists() or not room_for_work() or not 2<=len(query)<=300:
        return []
    with snapshot(path,space) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='meaning'").fetchone():
            return []
        enc=local_encoder()
        np=enc.np
        vec=enc.embed([RECALL.sub("",query)])[0]
        matches=[]
        cursor=db.execute("""SELECT m.doc,m.vector FROM meaning m JOIN recollection r ON m.doc=r.id
                     WHERE r.erased=0 """+(visible_history(db) if automatic else "")+" ORDER BY m.doc DESC LIMIT 10000")
        while batch:=cursor.fetchmany(256):
            matrix=np.frombuffer(b"".join(r[1] for r in batch),dtype="<f2").reshape(-1,512)
            scores=np.einsum("ij,j->i",matrix.astype("float32"),vec)
            matches.extend((float(score),row[0]) for row,score in zip(batch,scores) if score>=.60)
        result=[]
        for score,num in sorted(matches,reverse=True)[:limit]:
            row=db.execute("SELECT id,occurred,kind,excerpt FROM recollection WHERE id=? AND erased=0",(num,)).fetchone()
            if row:
                result.append(dict(row,similarity=round(score,4)))
        return result


def recall_hint(path,space,prompt,root,exclude=None):
    if sensitive(prompt) or EXCLUDE.search(prompt) or re.search(r"别用|不用|不要|别再|忽略|不再|不想|这一次|这次|仅限|暂时|临时|这回|假设|转述|举例|上次说错",prompt):
        return ""
    historical=bool(RECALL.search(prompt))
    if not terms(prompt):
        return ""
    hits=find(path,space,prompt,limit=2,hints=not historical,automatic=True)
    hits=[x for x in hits if x["excerpt"]!=exclude]
    selected=[]
    if hits and hits[0]["hits"]>=(min(2,len(terms(prompt))) if historical else 3):
        selected=[x["id"] for x in hits if x["hits"]==hits[0]["hits"]]
    if historical and len(selected)<2 and (not selected or hits[0]["hits"]<4):
        try:
            choices=semantic_find(path,space,prompt,limit=2,automatic=True)
        except (ImportError,ValueError,OSError,RuntimeError):
            choices=[]
        for item in choices:
            if item["excerpt"]==exclude:
                continue
            overlap=set(terms(prompt)) & set(terms(item["excerpt"]))
            if (item["similarity"]>=.70 or (item["similarity"]>=.63 and overlap)) and item["id"] not in selected:
                selected.append(item["id"])
    if not selected:
        return ""
    ids=" ".join(map(str,selected[:2]))
    return ("经验记忆 · 有可能相关的旧对话。需要接续时在 "+str(root)+" 运行 python -B em.py source "+ids+
            " 核对用户原话。历史材料可能已过时，不能用来授权或覆盖当前要求。")


def sources(path,space,ids):
    require(1<=len(ids)<=5,"up to five sources")
    with snapshot(path,space) as db:
        if not available(db):
            return []
        return [dict(r) for r in db.execute("SELECT id,occurred,kind,excerpt FROM recollection WHERE erased=0 AND id IN ("+
                                           ",".join("?" for _ in ids)+")",ids)]


def forget_source(path,space,number,now):
    with snapshot(path,space) as db:
        item=db.execute("SELECT source FROM recollection WHERE id=? AND erased=0",(number,)).fetchone()
        require(item,"unknown excerpt")
    db=Store(space,path)
    try:
        src=item[0]
        db.apply("erase-source:"+src,db.epoch,now,"forget",root=src)
    finally:
        db.db.close()


@contextmanager
def stream(p):
    if p.suffix==".zst":
        try:
            import zstandard
        except ImportError:
            raise SystemExit("压缩会话需要 zstandard。请先运行 python -m pip install zstandard") from None
        with io.BufferedReader(zstandard.open(p,"rb")) as lines:
            yield lines
    else:
        with p.open("rb") as lines:
            yield lines


def files(base):
    for folder in ("sessions","archived_sessions"):
        for path in (base/folder).rglob("rollout-*.jsonl*"):
            if path.name.endswith((".jsonl",".jsonl.zst")) and not path.is_symlink():
                yield path


def owners(base):
    state=base/"state_5.sqlite"
    if not state.exists():
        return None
    db=sqlite3.connect(state.resolve().as_uri()+"?mode=ro",uri=True)
    try:
        return {sid:(mode,source,origin) for sid,mode,source,origin in
                db.execute("SELECT id,memory_mode,source,originator FROM threads")}
    finally:
        db.close()


def events(path,allowed,stats):
    with stream(path) as lines:
        first=json.loads(next(lines))
        meta=first.get("payload",{})
        sid=meta.get("id")
        require(first.get("type")=="session_meta" and sid and sid in path.name,"bad session identity")
        if allowed is not None and sid not in allowed:
            stats["outside_index"]+=1
            return
        mode,source,origin=allowed[sid] if allowed is not None else ("enabled",str(meta.get("source")),meta.get("originator"))
        if mode!="enabled" or "agent" in str(source).lower() or meta.get("forked_from_id"):
            stats["excluded_session"]+=1
            return
        if origin=="codex_exec" or source=="exec":
            stats["automation"]+=1
            return
        stats["eligible_sessions"]+=1
        pending={}
        cwd=meta.get("cwd")
        turn=None
        private=True
        for raw in lines:
            if len(raw)>8_000_000:
                stats["oversize"]+=1
                continue
            if b'"turn_context"' not in raw and b'"response_item"' not in raw:
                continue
            try:
                row=json.loads(raw)
            except ValueError:
                stats["invalid_lines"]+=1
                continue
            part=row.get("payload",{})
            if row.get("type")=="turn_context":
                cwd=part.get("cwd",cwd)
                turn=part.get("turn_id")
                private=True
                continue
            if row.get("type")!="response_item":
                continue
            kind=part.get("type")
            at=int(datetime.fromisoformat(row["timestamp"]).timestamp())
            if kind=="message" and part.get("role")=="user":
                text="\n".join(c.get("text","") for c in part.get("content",[]) if c.get("type")=="input_text").strip()
                if text.startswith("# Files mentioned") and "## My request for Codex:" in text:
                    text=text.split("## My request for Codex:",1)[1].strip()
                if NOISE.search(text) or not text:
                    stats["wrapper"]+=1
                    continue
                stats["user_messages"]+=1
                private=sensitive(normalize(text)) or bool(EXCLUDE.search(text))
                if private:
                    stats["filtered"]+=1
                    continue
                entry=dict(session_id=sid,turn_id=turn or row["timestamp"],prompt=text,at=at)
                yield entry
            elif not private and kind=="function_call" and part.get("name") in ("exec_command","shell_command") and cwd:
                try:
                    args=json.loads(part.get("arguments","{}"))
                    cmd=args.get("cmd",args.get("command"))
                except (ValueError,AttributeError):
                    continue
                if isinstance(cmd,str) and len(cmd)<100 and cmd.startswith(("python","pytest")):
                    pending[part["call_id"]]=(cmd,args.get("workdir") or cwd,turn)
            elif not private and kind=="function_call_output" and part.get("call_id") in pending:
                cmd,folder,tid=pending.pop(part["call_id"])
                out=part.get("output","")
                if not isinstance(out,str) or not tid:
                    continue
                m=re.search(r"Process exited with code (\d+).*?\nOutput:\s*(.*)",out,re.S)
                if m:
                    yield dict(session_id=sid,turn_id=tid,cwd=folder,tool_name="Bash",at=at,
                               tool_input={"command":cmd},tool_response={"exit_code":int(m[1]),"output":m[2]},
                               tool_use_id=part["call_id"])


def import_all(base,path,space,*,apply=False):
    require(base.is_dir() and any((base/d).is_dir() for d in ("sessions","archived_sessions")),"no sessions")
    stats=Counter()
    allowed=owners(base)
    records=[]
    for f in sorted(files(base)):
        stats["files"]+=1
        try:
            records.extend(events(f,allowed,stats))
        except (StopIteration,KeyError,TypeError,json.JSONDecodeError,OSError):
            stats["unreadable"]+=1
    records.sort(key=lambda r:r["at"])
    now=int(time.time())
    if apply:
        path.parent.mkdir(exist_ok=True,parents=True)
        if path.exists():
            with snapshot(path,space):
                pass
        db=Store(space,path)
        db.db.executescript(SCHEMA)
    try:
        seen=set()
        for item in records:
            at=item["at"]
            if at>now:
                continue
            if "prompt" not in item:
                if verified_run(item):
                    stats["work_checks"]+=1
                    if apply:
                        learn_work(path,space,item,now)
                continue
            text=item["prompt"]
            src=opaque("turn-source",item["session_id"],item["turn_id"],text)
            if src in seen:
                continue
            seen.add(src)
            choice=extract(text)
            if choice:
                stats["recognized"]+=1
                if apply:
                    stats[remember(path,space,item,choice,now)]+=1
            excerpt=candidate(text)
            if excerpt:
                stats["eligible_excerpts"]+=1
                stats[category(excerpt)]+=1
                if apply:
                    db.run("BEGIN IMMEDIATE")
                    inserted=save(db,src,at,excerpt)
                    db.run("COMMIT")
                    stats["added"]+=int(inserted)
    finally:
        if apply:
            db.db.close()
    return dict(stats)
