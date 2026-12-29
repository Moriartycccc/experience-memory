"""Small, dependency-free front end for Experience Memory."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time
import uuid

from learning.bridge import hint, install
from learning.context import dispatch, location, snapshot
from learning.release import ROOT, WORKSPACE
from learning.routing import ROUTES, TASKS


def emit(text):
    sys.stdout.buffer.write((text+"\n").encode("utf8"))


def canonical(task):
    return next((name for k,name in TASKS.items() if task in ROUTES[k]),task)


def status(db,space):
    emit("经验记忆  ·  Experience Memory  0.13.1")
    emit("空间  "+space)
    if db.exists():
        with snapshot(db,space) as conn:
            if conn.execute("PRAGMA quick_check(1)").fetchone()[0]!="ok":
                raise ValueError("invalid database")
            counts=dict(conn.execute("""SELECT grade,count(*) FROM head WHERE state='live'
              AND (until_at IS NULL OR until_at>?) GROUP BY grade""",(int(time.time()),)))
        emit(f"有效记录  明示 {counts.get('stated',0)}  有依据 {counts.get('supported',0)}  待验证 {counts.get('hypothesis',0)}")
    else:
        emit("还没有持久库。首次写入时创建。")
    config=ROOT/".codex"/"hooks.json"
    emit("项目钩子文件  "+("存在，运行状态请在 Codex /hooks 查看" if config.is_file() else "未安装"))
    emit("运行 python em.py open 打开本地管理页，或用 python em.py memories 查看摘要。")


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace",default=WORKSPACE,help="独立工作空间")
    p.add_argument("--db",help="指定专用数据库，默认放在 private/")
    sub=p.add_subparsers(dest="cmd")
    for name,desc in [("status","检查本地库"),("demo","用临时库体验跨会话学习"),
                      ("install","生成项目钩子，保留现有配置")]:
        sub.add_parser(name,help=desc)
    sub.choices["install"].add_argument("--read-only",action="store_true",help="仅提示，不自动学习")
    sub.add_parser("daily",help="安装用户级日常学习入口，需在 Codex 审核").add_argument(
        "--read-only",action="store_true",help="仅提示，不自动学习")
    sub.add_parser("model",help="本地模型状态与后台学习").add_argument("state",choices=("on","off","status","setup"),nargs="?",default="status")
    r=sub.add_parser("relearn",help="用本地模型分析本库已导入且尚未处理的原话")
    r.add_argument("--limit",type=int,default=0,help="限制处理批次数，零为全部")
    sub.add_parser("cards",help="按可信程度列出模型归纳")
    sub.add_parser("card",help="核对一到两条归纳与引文").add_argument("ids",type=int,nargs="+")
    sub.add_parser("open",help="在本机浏览器中查看、纠正和停用经验")
    sub.add_parser("memories",help="查看有效的自动记忆及候选")
    sub.add_parser("recall",help="只读取指定的有效自动记忆").add_argument("ids",type=int,nargs="+")
    sub.add_parser("learning",help="暂停或恢复本机自动学习").add_argument("state",choices=("on","off","status"))
    remove=sub.add_parser("forget-auto",help="忘记一条自动记忆及其旧版")
    remove.add_argument("revision",type=int)
    remove.add_argument("--confirm",action="store_true",required=True)
    hist=sub.add_parser("history",help="清点个人 Codex 会话。仅 --apply 导入可用的历史原话")
    hist.add_argument("--home",type=Path,help="Codex 数据根目录")
    hist.add_argument("--apply",action="store_true",help="建立仅限本机的明文历史索引")
    sub.add_parser("index-history",help="用已安装的本地 BGE 为历史原话建向量索引")
    search=sub.add_parser("find",help="搜索历史原话")
    search.add_argument("query")
    search.add_argument("--semantic",action="store_true",help="按本地向量相似度查找")
    sub.add_parser("source",help="按编号核对原话").add_argument("ids",nargs="+",type=int)
    erase=sub.add_parser("forget-source",help="删除原话和直接派生记录")
    erase.add_argument("number",type=int)
    erase.add_argument("--confirm",action="store_true",required=True)
    sub.add_parser("preview",help="预览提示，不发送消息").add_argument("prompt")
    for name,desc in [("show","查看任务要求"),("remember","记一条明确要求"),
                      ("correct","更正已有要求"),("pause","停用已有要求")]:
        a=sub.add_parser(name,help=desc)
        a.add_argument("task",help="稳定的任务名")
        if name!="show":
            a.add_argument("--facet",default="default",help="同一个任务下区分不同的要求")
        if name in ("remember","correct"):
            a.add_argument("text",nargs="?",help="用户明确要求，省略时从标准输入读取")
        if name in ("correct","pause"):
            a.add_argument("--revision",type=int,required=True,help="show 中的当前版本号")
    a=sub.add_parser("forget",help="撤回来源及派生经验，不可撤销")
    a.add_argument("episode",help="保存时返回的来源 ID")
    a.add_argument("--confirm",action="store_true",required=True,help="已核对准确来源")
    args=p.parse_args(argv)
    path=location(args.workspace,args.db)
    cmd=args.cmd or "status"
    now=int(time.time())
    def call(action, **payload):
        return dispatch(path,args.workspace,action,payload,now)
    if cmd=="status":
        status(path,args.workspace)
    elif cmd=="demo":
        from learning.persistence_demo import exercise
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            result=exercise(Path(folder)/"trial.sqlite")
        emit("初次导入   007 → "+result["initial"]["output"])
        emit("同一次工作重试没有增加证据。两份独立单据通过检查后，方法才可用。")
        emit("新进程导入 00042 → "+result["automatic"]["output"])
        emit("反例出现后暂停旧方法。更正与撤回测试通过。演示库已清理。")
    elif cmd in ("daily","install"):
        import os
        from learning.hooks import install_at
        if args.db or args.workspace!=WORKSPACE:
            p.error("安装只对默认空间生效")
        if cmd=="daily":
            home=Path(os.environ.get("CODEX_HOME") or (Path.home()/".codex"))
            if not home.is_absolute() or not home.is_dir():
                p.error("请先安装并初始化 Codex")
            result=install_at(home/"hooks.json",ROOT,daily=True,learn=not args.read_only)
        else:
            result=install(learn=not args.read_only)
        emit(result+" · "+("只读提示" if args.read_only else "自动学习聊天偏好与受支持的工作检查")+
             "。请在 Codex /hooks 中审核命令。")
    elif cmd=="learning":
        if args.db or args.workspace!=WORKSPACE:
            p.error("开关仅用于默认自动入口")
        pause=path.parent/"learning.paused"
        if args.state=="off":
            pause.parent.mkdir(parents=True,exist_ok=True)
            pause.touch()
        elif args.state=="on":
            pause.unlink(missing_ok=True)
        emit("自动学习已暂停" if pause.exists() else "自动学习未暂停。需安装并信任学习入口才会运行。")
    elif cmd=="index-history":
        from learning.history import index_meanings
        emit("新增历史向量 "+str(index_meanings(path,args.workspace)))
    elif cmd in ("history","find","source","forget-source"):
        from learning.history import import_all,find,sources,forget_source
        if cmd=="history":
            import os
            base=args.home or Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
            emit(json.dumps(import_all(base,path,args.workspace,apply=args.apply),ensure_ascii=False))
        elif cmd=="forget-source":
            forget_source(path,args.workspace,args.number,now)
            emit("该原话及直接依赖已从本地经验库撤回。")
        else:
            from learning.history import semantic_find
            hits=((semantic_find if args.semantic else find)(path,args.workspace,args.query) if cmd=="find"
                  else sources(path,args.workspace,args.ids) if path.exists() else [])
            if not hits:
                emit("没有可用的历史原话。")
            for row in hits:
                emit("来源 #{}  {}  {}  {}".format(row["id"],time.strftime("%Y-%m-%d",time.localtime(row["occurred"])),
                     row["kind"],json.dumps(row["excerpt"],ensure_ascii=False)))
    elif cmd=="forget-auto":
        from learning.automatic import forget
        forget(path,args.workspace,args.revision,now)
        emit("已撤回该自动记忆及旧版本。")
    elif cmd in ("model","relearn","card","cards"):
        from learning.insights import report,view
        from learning.worker import run,verify,setup
        flag=path.parent/"model.enabled"
        if cmd=="model":
            if args.state!="status" and (args.db or args.workspace!=WORKSPACE):
                p.error("模型开关仅用于默认空间")
            if args.state in ("on","setup"):
                if args.state=="setup":
                    setup()
                else:
                    verify()
                flag.parent.mkdir(exist_ok=True,parents=True)
                flag.touch()
            elif args.state=="off":
                flag.unlink(missing_ok=True)
            emit("后台模型配置  "+("开启" if flag.is_file() else "关闭"))
            emit(json.dumps(report(path,args.workspace),ensure_ascii=False))
            latest=path.parent/"last-worker.json"
            if latest.is_file() and not args.db and args.workspace==WORKSPACE:
                emit("最近一次后台状态  "+latest.read_text(encoding="utf8")[:600])
        elif cmd=="relearn":
            if args.limit<0:
                p.error("limit must not be negative")
            emit(json.dumps(run(path,args.workspace,all_history=True,limit=args.limit),ensure_ascii=False))
        elif cmd=="cards":
            for row in view(path,args.workspace):
                emit(f'R{row["id"]} · {row["status"]} · {row["category"]} · {row["topic"]}  {row["summary"]}')
        else:
            if len(args.ids)>2 or min(args.ids)<=0:
                p.error("每次仅查一到两条")
            for cid in args.ids:
                for row in view(path,args.workspace,cid,proof=True):
                    if row["state"]!="muted":
                        emit(json.dumps(row,ensure_ascii=False))
    elif cmd=="open":
        from learning.desk import open_desk
        open_desk(path,args.workspace)
    elif cmd=="memories":
        from learning.review import overview,summary_text
        emit(summary_text(overview(path,args.workspace,now)))
    elif cmd=="recall":
        from learning.automatic import inventory
        if len(args.ids)>3:
            p.error("每次最多三条")
        rows=[r for i in args.ids for r in inventory(path,args.workspace,now,i)
              if r["grade"] in ("stated","supported")]
        if not rows:
            emit("无匹配的自动记忆。")
        for row in rows:
            emit(json.dumps(row,ensure_ascii=False))
    elif cmd=="preview":
        from learning.automatic import advice
        from learning.history import recall_hint
        result=hint(args.prompt,path,args.workspace,now)
        if not (path.parent/"learning.paused").exists():
            result=result or advice(path,args.workspace,args.prompt,Path.cwd(),ROOT,now)
            from learning.insights import cue_hint
            result=result or cue_hint(path,args.workspace,args.prompt,ROOT) or recall_hint(path,args.workspace,args.prompt,ROOT)
        emit(result or "没有适用提示。")
    elif cmd=="forget":
        reply=call("forget",episode=args.episode)
        emit("撤回结果  "+reply["status"])
    elif cmd=="show":
        task=canonical(args.task)
        out=call("read",task=task,limit=8,budget=4000,omit=["answer_length"])
        for x in out["items"]:
            facet=x["facet"].removeprefix("note.")
            emit(f"{task}  ·  {facet}  ·  版本 {x['revision']}")
            emit(json.dumps(x["value"],ensure_ascii=False) if isinstance(x["value"],dict) else x["value"])
        if not out["items"]:
            emit("没有适用要求。")
        # A blocked slot still needs its revision to explicitly re-enable it.
        if path.exists():
            from learning.context import task_scope
            from spec.reference import encode
            with snapshot(path,args.workspace) as db:
                rows=db.execute("""SELECT facet,h.id,h.state FROM slot s JOIN head h ON h.slot=s.id
                         WHERE family='B' AND subject='self' AND context=? AND facet LIKE 'note.%'
                           AND h.state!='live' LIMIT 8""",(encode(task_scope(task)),))
                for facet,rev,state in rows:
                    emit(f"{task}  ·  {facet.removeprefix('note.')}  ·  版本 {rev}  ·  {state}")
    else:
        request=dict(task=canonical(args.task),facet=args.facet,id=uuid.uuid4().hex,
                     episode=uuid.uuid4().hex,at=now)
        if cmd!="pause":
            request["text"]=args.text or sys.stdin.buffer.read(4096).decode("utf-8-sig").strip()
        if cmd!="remember":
            request["revision"]=args.revision
        elif call("inspect",task=request["task"],facet=args.facet)["state"]!="empty":
            p.error("已有同名要求，请先 show，再用 correct 和当前 --revision 更正。")
        result=call("block" if cmd=="pause" else cmd,**request)
        emit(("已停用" if cmd=="pause" else "已保存")+f"  ·  版本 {result['revision']}")
        emit("来源 ID  "+request["episode"]+"  请保留，撤回时使用。")


if __name__=="__main__":
    try:
        main()
    except (ImportError,ValueError,TypeError,KeyError,OSError,sqlite3.Error,RuntimeError):
        sys.exit("未完成操作。请核对数据库、工作空间、版本、来源及输入是否符合长期保存条件。")
