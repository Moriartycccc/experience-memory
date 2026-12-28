"""Human review of current decisions. Mutations require a fresh revision and workspace epoch."""
import json
import time
import uuid

from spec.reference import Store,require
from .automatic import sensitive,forget
from .context import snapshot
from .engine import LOCAL,PROXY,DISCARD,MAYBE,opaque
from .history import available

LABELS={
    "auto.length":"回答长短","auto.order":"回答顺序","auto.examples":"举例方式",
    "auto.conversation":"聊天方式","auto.charts":"图表可读性","auto.receipt":"消息回执",
    "auto.format":"文档格式","auto.reproduce":"故障复现","auto.task":"任务要求",
    "auto.taste":"个人喜好","auto.unittest":"单元测试","auto.pytest":"回归测试",
    "tracked_source":"源码打包","answer_length":"回答长短","examples":"解释概念",
    "sequence":"任务步骤","format":"文档格式","reproduce":"故障复现"
}
STATES={"stated":"明确要求","supported":"验证支持","hypothesis":"待验证","disputed":"有反例",
        "blocked":"已封锁","invalid":"已失效","expired":"已过期","muted":"已停用","future":"尚未生效"}


def muted(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='muted' AND type='table'").fetchone():
        return set()
    return {r[0] for r in db.execute("SELECT slot FROM muted")}


def state(row,now):
    if row["state"]!="live":
        return row["state"]
    if row["since"]>now:
        return "future"
    if row["until_at"] is not None and row["until_at"]<=now:
        return "expired"
    return row["grade"]


def record(row,disabled,now):
    facet=row["facet"]
    grade=state(row,now)
    enabled=grade in ("stated","supported") and row["slot"] not in disabled
    value=json.loads(row["payload"])["value"] if row["payload"] else ""
    text=value.get("step","") if isinstance(value,dict) else value
    title=LABELS.get(facet,"手动要求" if facet.startswith("note.") else "其他记录")
    edit=bool(row["family"]=="B" and grade=="stated" and
              (facet.startswith("note.") or facet.startswith("auto.")))
    return dict(id=row["id"],title=title,group="work" if row["family"]=="C" else "personal",
                grade=grade,display=STATES.get(grade,grade),since=row["since"],enabled=enabled,
                muted=row["slot"] in disabled,text=text,value=value,episodes=row["episodes"],
                edit=edit,canMute=grade in ("stated","supported"),
                canForget=facet.startswith("auto."),facet=facet)


def overview(path,space,now=None):
    now=int(time.time()) if now is None else now
    from .insights import view, report
    result=dict(space=space,epoch=0,rows=[],excerpts=0,leads=0,
                cards=view(path,space),queue=report(path,space)["jobs"])
    if not path.exists():
        return result
    with snapshot(path,space) as db:
        result["epoch"]=db.execute("SELECT epoch FROM space").fetchone()[0]
        hidden=muted(db)
        rows=db.execute("""SELECT h.*,s.family,s.facet,
             (SELECT count(DISTINCT e.root) FROM evidence v JOIN event e ON e.id=v.event
              WHERE v.rev=h.id AND e.erased IS NULL AND v.stance='support') AS episodes
             FROM head h JOIN slot s ON s.id=h.slot WHERE h.state!='erased'
             AND s.facet NOT LIKE 'episode.%' AND s.facet NOT LIKE 'link.%'
             ORDER BY h.epoch DESC""")
        result["rows"]=[record(r,hidden,now) for r in rows]
        if available(db):
            result["excerpts"],result["leads"]=db.execute(
                "SELECT count(*),count(CASE WHEN kind!='history' THEN 1 END) FROM recollection WHERE erased=0").fetchone()
    return result


def evidence(path,space,revision):
    with snapshot(path,space) as db:
        require(db.execute("SELECT 1 FROM head WHERE id=? AND state!='erased'",(revision,)).fetchone(),
                "stale decision")
        rows=db.execute("""SELECT e.root,e.role,e.happened,v.stance FROM evidence v
            JOIN event e ON e.id=v.event WHERE v.rev=? AND e.erased IS NULL
            ORDER BY e.happened DESC LIMIT 20""",(revision,))
        items=[]
        has_sources=available(db)
        for row in rows:
            item=dict(role=row["role"],at=row["happened"],stance=row["stance"])
            if has_sources:
                src=db.execute("SELECT id,excerpt FROM recollection WHERE source=? AND erased=0",(row["root"],)).fetchone()
                if src:
                    item.update(number=src["id"],quote=src["excerpt"])
            items.append(item)
        return items


def update(path,space,action,revision,epoch,text=None,now=None):
    require(type(revision) is int and type(epoch) is int and action in ("mute","resume","edit","forget"),"bad request")
    now=int(time.time()) if now is None else now
    with snapshot(path,space) as db:
        require(db.execute("SELECT epoch FROM space").fetchone()[0]==epoch,"stale")
        row=db.execute("""SELECT h.*,s.family,s.subject,s.facet,s.context,0 AS episodes FROM head h
                         JOIN slot s ON s.id=h.slot WHERE h.id=? AND h.state!='erased'""",(revision,)).fetchone()
        require(row and not row["facet"].startswith(("link.","episode.")),"stale decision")
        current=record(row,muted(db),now)
    if action=="forget":
        require(current["canForget"],"not automatic")
        forget(path,space,revision,now,expected=epoch)
        return
    store=Store(space,path)
    try:
        if action in ("mute","resume"):
            require(current["canMute"] and current["muted"]==(action=="resume"),"not applicable")
            store.run("BEGIN IMMEDIATE")
            require(store.epoch==epoch,"stale")
            if action=="mute":
                store.run("INSERT INTO muted VALUES(?,?)",(row["slot"],now))
            else:
                store.run("DELETE FROM muted WHERE slot=?",(row["slot"],))
            store.run("UPDATE space SET epoch=epoch+1")
            store.run("COMMIT")
            return
        require(current["edit"] and isinstance(text,str) and text.strip()==text and 2<=len(text)<=160
                and text!=current["text"] and not sensitive(text)
                and not any(rx.search(text) for rx in (PROXY,LOCAL,DISCARD,MAYBE))
                and not any(c in text for c in "?？"),"invalid edit")
        kind=row["facet"]
        if kind=="auto.task":
            require(text.partition(" · ")[0]==current["text"].partition(" · ")[0] and
                    len(text.partition(" · ")[2])>=2,"task changed")
        if kind=="auto.taste":
            require(text.partition(" · ")[2]==current["text"].partition(" · ")[2] and
                    text.partition(" · ")[0] in ("喜欢","不喜欢"),"object changed")
        ident=uuid.uuid4().hex
        store.apply("desk:"+ident,epoch,now,"event",eid=opaque("desk",ident),root=opaque("episode",ident),
                    actor="user",role="resolve",happened=now,
                    k=tuple(row[t] for t in ("family","subject","facet","context")),value=text)
    finally:
        store.db.close()


def history_page(path,space,query,page):
    require(isinstance(query,str) and len(query)<=120 and type(page) is int and 0<=page<=100000,"bad search")
    if not path.is_file():
        return dict(total=0,rows=[])
    with snapshot(path,space) as db:
        if not available(db):
            return dict(total=0,rows=[])
        clause=" FROM recollection WHERE erased=0 AND instr(lower(excerpt),lower(?))>0"
        total=db.execute("SELECT count(*)"+clause,(query,)).fetchone()[0]
        rows=db.execute("SELECT id,kind,occurred,excerpt"+clause+" ORDER BY occurred DESC,id DESC LIMIT 16 OFFSET ?",
                        (query,page*16))
        return dict(total=total,rows=[dict(r) for r in rows])


def summary_text(info):
    active=[r for r in info["rows"] if r["enabled"]]
    n=sum(r["group"]=="personal" for r in active)
    lines=[f"明确要求与工作方法 {len(active)} 条 · 个人要求 {n} · 工作经验 {len(active)-n}",
           f"历史原话 {info['excerpts']} 段，其中 {info['leads']} 段是线索，不自动当作结论。"]
    cards=info.get("cards",[])
    refs=sum(c["state"] in ("confirmed","reference") for c in cards)
    waiting=sum(c["state"] in ("tentative","conflict") for c in cards)
    if cards:
        lines.append(f"模型归纳 {len(cards)} 条 · 可按话题查阅 {refs} · 待核对 {waiting} · 停用 {len(cards)-refs-waiting}")
    for r in info["rows"]:
        grade="已停用" if r["muted"] else r["display"]
        lines.append(f"#{r['id']}  {r['title']}  {grade}  {r['text'] or '不再采用'}")
    if cards:
        lines.append("运行 python em.py cards 分项查看模型归纳。")
    lines.append("运行 python em.py open 查看依据、修改和停用。")
    return "\n".join(lines)
