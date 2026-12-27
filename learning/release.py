"""Build a project ZIP from a committed Git tree and record only a verified result."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sqlite3
import tempfile
import time
import zipfile

from spec.reference import require
from .context import dispatch, location
from .engine import opaque

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = "experience-memory"
SCOPE = dict(goal="release",artifact="source_zip",environment="git_experience_memory_v1")
FACET = "tracked_source"
METHOD = dict(step="用 git -c core.autocrlf=false archive 从固定提交导出源码包，包含 .agents 下的项目技能",
              verify="对照提交清单逐文件读回并核验，排除工作缓存和私有库",
              **{"except":"不适用于包含未提交修改或个人数据的备份"})
REQUIRED = {"README.md", "spec/schema.sql", "learning/context.py", "learning/test_context.py",
            ".agents/skills/experience-memory/SKILL.md",
            ".agents/skills/experience-memory/agents/openai.yaml"}
FOLDERS = {"learning", "spec", "research", "design", "examples", ".agents"}
EXTENSIONS = {".py", ".sql", ".md", ".ndjson", ".json", ".yaml"}


def git(*args, root=ROOT, data=None):
    return subprocess.run(["git","-C",str(root),*args],input=data,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,check=True,timeout=60).stdout


def allowed(name):
    parts = name.split("/")
    return (name in {"learning/desk.html","design/desk.png","Open-Memory.cmd",".gitignore","LICENSE","README.md","README.en.md","requirements-semantic.txt","em.py",
                    ".github/workflows/test.yml","CONTRIBUTING.md","SECURITY.md"} or
            (parts[0] in FOLDERS and len(parts)>1 and Path(name).suffix in EXTENSIONS
             and "\\" not in name and ":" not in name
             and not any(p.casefold() in {"", ".", "..", "work", "private", ".git", "__pycache__"}
                         or p.casefold().startswith(".env") for p in parts)))


def manifest(root, commit):
    expected = {}
    for entry in git("ls-tree","-rz",commit,root=root).split(b"\0"):
        if not entry:
            continue
        header, raw = entry.split(b"\t",1)
        mode, kind, blob = header.decode().split()
        name = raw.decode()
        require(mode in {"100644","100755"} and kind=="blob" and allowed(name),
                "review non-source or unexpected archive path")
        expected[name]=blob
    require(REQUIRED <= expected.keys(),"missing required project files")
    return expected


def validate(path, commit, expected, root):
    with zipfile.ZipFile(path) as archive:
        names=[m.filename for m in archive.infolist() if not m.is_dir()]
        if (archive.comment!=commit.encode() or len(names)!=len(expected) or set(names)!=set(expected)
                or any(m.file_size>8_000_000 for m in archive.infolist())
                or sum(m.file_size for m in archive.infolist())>64_000_000):
            return False
        # Read each Git blob from the local object database in one process.
        blobs=git("cat-file","--batch",root=root,data="".join(expected[k]+"\n" for k in names).encode())
        start=0
        for name in names:
            end=blobs.index(b"\n",start)
            oid,kind,size=blobs[start:end].decode().split()
            start=end+1
            size=int(size)
            require(kind=="blob" and oid==expected[name],"unavailable local object")
            if archive.read(name)!=blobs[start:start+size]:
                return False
            start+=size+1
        return True


def trace(tree, passed, now):
    # Path, time, filename and conversation ID cannot turn a retry into new evidence.
    episode="release-"+tree
    check=dict(**SCOPE,facet=FACET,method=METHOD,performed=True,attributed=True,
               expected=True,observed=passed)
    return dict(id=opaque("source-zip",tree,passed),episode=episode,at=now,check=check)


def record(db, workspace, tree, passed, now):
    from .context import snapshot
    from spec.reference import key
    data=trace(tree,passed,now)
    if db.exists():
        k=key("C","agent",FACET,**SCOPE)
        eid=opaque("fragment",data["id"],k,"check" if passed else "failure")
        with snapshot(db,workspace) as conn:
            row=conn.execute("SELECT happened FROM event WHERE id=?",(eid,)).fetchone()
            if row:
                data["at"]=row[0]
    return dispatch(db,workspace,"check",data,now)


def build(root, output, db=None, workspace=WORKSPACE, ref="HEAD"):
    root, output = Path(root).resolve(), Path(output).resolve()
    require(output.suffix.lower()==".zip" and not output.exists(),"new zip path required")
    require(git("rev-parse","--show-toplevel",root=root).decode().strip().replace("\\","/").casefold()
            ==root.as_posix().casefold(),"run in project root")
    commit=git("rev-parse","--verify","--end-of-options",ref+"^{commit}",root=root).decode().strip()
    tree=git("rev-parse",commit+"^{tree}",root=root).decode().strip()
    expected=manifest(root,commit)
    output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate=Path(tmp)/"source.zip"
        git("-c","core.autocrlf=false","archive","--format=zip","--output="+str(candidate),commit,root=root)
        passed=validate(candidate,commit,expected,root)
        info=dict(commit=commit,episode="release-"+tree,files=len(expected),verified=passed)
        if db is not None:
            info["receipt"]=record(Path(db),workspace,tree,passed,int(time.time()))
        require(passed,"archive validation failed")
        # Same-volume hard link is atomic and refuses to overwrite an existing ZIP.
        os.link(candidate,output)
        return info


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--record",action="store_true")
    p.add_argument("--workspace",default=WORKSPACE)
    p.add_argument("--db")
    a=p.parse_args()
    require(a.record or not a.db,"--db requires --record")
    require(not git("status","--porcelain","--untracked-files=normal"),"commit changes first")
    db=location(a.workspace,a.db) if a.record else None
    return build(ROOT,a.output,db,a.workspace)


if __name__=="__main__":
    try:
        print(json.dumps(main()))
    except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError,zipfile.BadZipFile) as exc:
        sys.exit("Release stopped. Check clean Git tree, source manifest, database and unused ZIP path. "+type(exc).__name__)
