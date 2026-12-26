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
    emit("经验记忆  ·  Experience Memory  0.10")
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
    emit("运行 python em.py demo 可用临时库体验，--help 查看命令。")


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace",default=WORKSPACE,help="独立工作空间")
    p.add_argument("--db",help="指定专用数据库，默认放在 private/")
    sub=p.add_subparsers(dest="cmd")
    for name,desc in [("status","检查本地库"),("demo","用临时库体验跨会话学习"),
                      ("install","生成项目钩子，保留现有配置")]:
        sub.add_parser(name,help=desc)
    sub.add_parser("daily",help="安装可选的用户级日常入口，需在 Codex 审核")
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
    elif cmd=="daily":
        import os
        import subprocess
        import re
        if args.db or args.workspace!=WORKSPACE:
            p.error("安装只对默认空间生效")
        home=Path(os.environ.get("CODEX_HOME") or (Path.home()/".codex"))
        installer=(ROOT/"learning/daily.py").resolve(strict=True)
        if not home.is_absolute() or not home.is_dir():
            p.error("请先安装并初始化 Codex")
        command=subprocess.list2cmdline([str(Path(sys.executable).resolve()),"-I","-B",str(installer)])
        if re.search(r"[\r\n&|<>$%!\x60;()']",command):
            p.error("请使用不含 shell 特殊字符的路径")
        target=home/"hooks.json"
        expected={"hooks":{"UserPromptSubmit":[{"hooks":[{"type":"command","command":command,"timeout":3}]}]}}
        if target.exists():
            if target.is_symlink() or json.loads(target.read_bytes())!=expected:
                p.error("已存在其他钩子，请手动合并。原文件未改动。")
            emit("已有相同的日常入口。")
        else:
            with target.open("x",encoding="utf8") as f:
                json.dump(expected,f,ensure_ascii=False,indent=2)
                f.write("\n")
            emit("已生成日常钩子。请在 Codex /hooks 中审核命令。")
    elif cmd=="install":
        if args.db or args.workspace!=WORKSPACE:
            p.error("安装只对默认空间生效")
        emit(("已创建" if install()=="created" else "已存在")+"项目钩子。请在 Codex 中审核 /hooks。")
    elif cmd=="preview":
        emit(hint(args.prompt,path,args.workspace,now) or "没有适用提示。")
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
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error,RuntimeError):
        sys.exit("未完成操作。请核对数据库、工作空间、版本、来源及输入是否符合长期保存条件。")
