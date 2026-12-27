"""Read-only legacy adapter or an explicitly installed local learning hook."""
import json
from pathlib import Path
import re
import sys
import time


def daily_cwd(value, documents):
    """Accept only the two personal workspace roots and date-based projectless chats."""
    if not isinstance(value,str) or not Path(value).is_absolute():
        return False
    cwd=Path(value).resolve(strict=True)
    if not cwd.is_dir():
        return False
    parent=Path(__file__).resolve().parents[2]
    if cwd==(documents/"codex-work").resolve() or (parent.name.casefold()=="codex-work" and cwd==parent):
        return True
    home=(documents/"Codex").resolve()
    if not cwd.is_relative_to(home):
        return False
    parts=cwd.relative_to(home).parts
    if len(parts)!=2 or not re.fullmatch(r"20\d\d-\d\d-\d\d",parts[0]):
        return False
    return not (cwd/".git").exists() and not (cwd.parent/".git").exists()


def possible_note(root, prompt):
    """A cheap negative lookup. Always recheck status and policy in context.read."""
    from learning.routing import ROUTES, TASKS, route, prefix
    text=prefix(prompt)
    if not text:
        return False
    kind=route(prompt)
    if kind in TASKS:
        names=[TASKS[kind]]
    else:
        if kind or any(a in text for phrases in ROUTES.values() for a in phrases):
            return False
        leading=re.match(r"[一-鿿a-z0-9 _-]{3,80}",text)
        if not leading:
            return False
        names=[" ".join(text[:i].split()) for i in range(3,len(leading[0])+1)]
    import hashlib
    import sqlite3
    def digest(tag,value):
        b=json.dumps([tag,value],ensure_ascii=False,separators=(",",":")).encode()
        return hashlib.sha256(b).hexdigest()[:32]
    path=root/"private"/(digest("space","experience-memory")+".sqlite")
    if not path.is_file():
        return False
    contexts=['{"artifact":"task","goal":"'+digest("task",name)+'"}' for name in names]
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.03)
    try:
        return db.execute("""SELECT 1 FROM slot WHERE family='B' AND subject='self'
                         AND facet LIKE 'note.%' AND context IN ("""
                         +",".join("?" for _ in contexts)+") LIMIT 1",contexts).fetchone() is not None
    finally:
        db.close()


def respond(data, documents, root):
    if not isinstance(data,dict) or data.get("hook_event_name")!="UserPromptSubmit":
        return {}
    if not daily_cwd(data.get("cwd"),documents):
        return {}
    prompt=data.get("prompt")
    if not isinstance(prompt,str) or not 1<=len(prompt)<=2000:
        return {}
    text=prompt.strip().rstrip("。！!")
    if not text or len(text)<3:
        return {}
    explicit=any(term in text.casefold() for term in ("经验记忆","记忆项目","experience memory"))
    if not explicit and not possible_note(root,prompt):
        return {}
    from learning.bridge import hint, route, prefix
    from learning.context import location
    from learning.release import WORKSPACE
    db=location(WORKSPACE)
    now=int(time.time())
    if text in ("经验记忆自检","测试经验记忆","经验记忆接入测试"):
        verified=hint("打包经验记忆",db,WORKSPACE,now)
        message=("经验记忆本地只读钩子已触发。自检代号 EM9-DAILY。"
                 +("已读到源码打包的双来源验证经验。" if verified else "当前没有可用的双来源打包经验。")
                 +"仅报告这次检查的实际状态，不代表自动记录了对话。")
    elif re.match(r"^(?:请|帮我|用|在|把|将| )*经验记忆[里中，,:： ]*(?:记住|记录|保存|更正|修改|忘掉|忘记|查找|查看|查询|停用)",text):
        message=("用户正在使用本地经验记忆。按项目技能 "+str(root/".agents/skills/experience-memory/SKILL.md")+
                 " 处理，仅在用户明确指定时写入。只操作该项目数据库，不改 Codex 全局记忆。")
    elif not prefix(prompt):
        return {}
    elif re.match(r"^(?:我们|请|帮我)?(?:继续|接着|回到|聊聊|研究|开发|推进)(?:做|上次的|那个|一下|研究|开发|推进| ){0,3}(?:经验记忆|记忆项目|experience memory)",text,re.I):
        message=("正在接续本机经验记忆项目。仓库位于 "+str(root)+
                 "。先检查当前 Git 分支和 work 目录最新的 handoff-experience 交接。历史记录仅供参考。")
    else:
        if route(prompt)=="release" and "经验记忆" not in text and "experience memory" not in text.casefold():
            return {}
        message=hint(prompt,db,WORKSPACE,now)
        if not message:
            return {}
        if "$experience-memory" in message:
            message+=" 该技能的本地位置为 "+str(root/".agents/skills/experience-memory/SKILL.md")+"。"
    return {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":message}}


def main():
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    raw=sys.stdin.buffer.read(131073)
    if len(raw)>131072:
        return {}
    return respond(json.loads(raw.decode("utf-8-sig")),Path.home()/"Documents",root)


if __name__=="__main__":
    if sys.argv[1:] in (["--learn"],["--work"]):
        root=Path(__file__).resolve().parents[1]
        sys.path.insert(0,str(root))
        from learning.hooks import run
        run(root,True,sys.argv[1]=="--work")
        sys.exit(0)
    try:
        payload=json.dumps(main(),ensure_ascii=False)
    except Exception:
        payload="{}"
    sys.stdout.buffer.write((payload+"\n").encode("utf8"))
