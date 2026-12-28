"""A bounded local llama.cpp worker. Only this module loads the model; prompt hooks never wait."""
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

from spec.reference import require
from .automatic import open_store
from .capacity import available_mib,room_for_work
from .context import location
from .insights import process_batch, combine, report, schedule
from .history import available
from .local_model import LocalChat, GenerationError
from .release import ROOT, WORKSPACE

RUNTIME=ROOT/"work"/"model13"
WEIGHTS="3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
SERVER="0ff553d37a61fd652bc60baabbc88cf7b6a4160efe4919c1171841877406eb8b"
HIDDEN=getattr(subprocess,"CREATE_NO_WINDOW",0)


def digest(path):
    sha=hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):
            sha.update(chunk)
    return sha.hexdigest()


def verify(folder=RUNTIME):
    require(digest(folder/"verified.zip")==SERVER,"unverified runtime")
    directory=folder/"server"
    with zipfile.ZipFile(folder/"verified.zip") as archive:
        approved={f.filename for f in archive.infolist() if not f.is_dir()}
        require(approved=={str(p.relative_to(directory).as_posix()) for p in directory.rglob("*") if p.is_file()},
                "runtime directory mismatch")
        for name in approved:
            file=directory/name
            require(not file.is_symlink() and file.read_bytes()==archive.read(name),"runtime changed")
    require(digest(folder/"weights.gguf")==WEIGHTS,"unverified model")


def setup(folder=RUNTIME):
    """Explicit download only. Never replace an existing mismatched binary."""
    import shutil
    import urllib.request
    require(sys.platform=="win32","bundled setup supports Windows x64 only")
    folder.mkdir(parents=True,exist_ok=True)
    assets=[
        ("verified.zip",SERVER,"https://github.com/ggml-org/llama.cpp/releases/download/b13640/llama-b13640-bin-win-vulkan-x64.zip"),
        ("weights.gguf",WEIGHTS,"https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
    ]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for name,want,url in assets:
            dest=folder/name
            if not dest.exists():
                print("Downloading",name,flush=True)
                temp=Path(tmp)/name
                with urllib.request.urlopen(url,timeout=90) as src, temp.open("xb") as out:
                    shutil.copyfileobj(src,out,length=1024*1024)
                require(digest(temp)==want,"unexpected download")
                os.link(temp,dest)
            require(digest(dest)==want,"unexpected local file")
        if not (folder/"server").exists():
            stage=Path(tmp)/"server"
            with zipfile.ZipFile(folder/"verified.zip") as archive:
                archive.extractall(stage)
            stage.rename(folder/"server")
    verify(folder)


def capacity():
    if (available_mib() or 0)<2600:
        return False
    try:
        gpu=subprocess.run(["nvidia-smi","--query-gpu=memory.free,utilization.gpu",
            "--format=csv,noheader,nounits"],timeout=5,capture_output=True,creationflags=HIDDEN,check=True)
        free,load=map(int,gpu.stdout.splitlines()[0].split(b","))
        return free>=3900 and load<65
    except (OSError,ValueError,IndexError,subprocess.SubprocessError):
        return False


@contextmanager
def local_service(folder=RUNTIME):
    verify(folder)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    key=secrets.token_hex(32)
    old=os.environ.get("EXPERIENCE_MEMORY_LOCAL_KEY")
    os.environ["EXPERIENCE_MEMORY_LOCAL_KEY"]=key
    proc=None
    auth=None
    try:
        with tempfile.NamedTemporaryFile(dir=folder,delete=False,prefix="key-") as f:
            f.write(key.encode())
            auth=Path(f.name)
        exe=folder/"server"/"llama-server.exe"
        cmd=[str(exe),"-m",str(folder/"weights.gguf"),"--host","127.0.0.1","--port",str(port),
             "--api-key-file",str(auth),"--no-webui","-ngl","99","-c","6144","-np","1","-t","2"]
        proc=subprocess.Popen(cmd,cwd=exe.parent,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,creationflags=HIDDEN)
        for _ in range(120):
            if proc.poll() is not None:
                raise GenerationError("local server did not start")
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=1)
            ready=False
            try:
                conn.request("GET","/health",headers={"Authorization":"Bearer "+key})
                if conn.getresponse().status==200 and proc.poll() is None:
                    ready=True
            except OSError:
                pass
            finally:
                conn.close()
            if ready:
                auth.unlink(missing_ok=True)
                yield LocalChat(port,timeout=65)
                return
            time.sleep(.5)
        raise GenerationError("local server unavailable")
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if auth:
            auth.unlink(missing_ok=True)
        if old is None:
            os.environ.pop("EXPERIENCE_MEMORY_LOCAL_KEY",None)
        else:
            os.environ["EXPERIENCE_MEMORY_LOCAL_KEY"]=old


@contextmanager
def worker_lock(path):
    """OS locks release even when the worker is interrupted."""
    with path.open("a+b") as f:
        if f.tell()==0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def pending(db):
    return bool(db.run("""SELECT 1 FROM reflection_job WHERE status IN ('pending','selected')
          UNION ALL SELECT 1 FROM reflection WHERE kind!='link' AND linked=0 AND state='reference' LIMIT 1""").fetchone())


class Deferred(Exception):
    pass


def run(path,space,*,all_history=False,background=False,model=None,encoder=None,limit=0):
    """Process one queue, rechecking cancellation between generations and transactions."""
    path=Path(path)
    require(path.is_file(),"no database")
    enabled=path.parent/"model.enabled"
    pause=path.parent/"learning.paused"
    def active():
        return not pause.exists() and (not background or enabled.exists())
    if not active():
        return {"paused":True}
    with worker_lock(path.parent/"model.lock") as acquired:
        if not acquired:
            return {"busy":True}
        if background:
            time.sleep(12)
        db=open_store(path,space)
        calls=0
        try:
            if not available(db.db):
                return {"empty":True}
            if all_history:
                schedule(db)
            if not db.run("SELECT 1 FROM sqlite_master WHERE name='reflection_job'").fetchone() or not pending(db):
                return dict(calls=0,**report(path,space))
            if model is None and (not active() or not capacity()):
                return {"deferred":True}
            from contextlib import nullcontext
            with (local_service() if model is None else nullcontext(model)) as generate:
                start=time.monotonic()
                def guarded(*args):
                    nonlocal calls
                    if not active() or not room_for_work() or (background and time.monotonic()-start>95):
                        raise Deferred
                    calls+=1
                    result=generate(*args)
                    if not active():
                        raise Deferred
                    return result
                if model is None and encoder is None and (ROOT/"work"/"bge-zh"/"model_quantized.onnx").is_file():
                    try:
                        from .history import local_encoder
                        encoder=local_encoder()
                    except (ImportError,ValueError,OSError,RuntimeError):
                        encoder=None
                count=0
                while active() and (not limit or count<limit):
                    if background and time.monotonic()-start>85:
                        break
                    try:
                        if not process_batch(db,guarded) and not combine(db,guarded,encoder):
                            break
                    except Deferred:
                        break
                    count+=1
                    if not background and count%20==0:
                        print(json.dumps(dict(calls=calls,**report(path,space))),flush=True)
            return dict(calls=calls,**report(path,space))
        finally:
            db.db.close()


def wake(path):
    """No raw text, keys or user-controlled arguments on the worker command line."""
    if not (path.parent/"model.enabled").is_file() or (path.parent/"learning.paused").exists():
        return
    with worker_lock(path.parent/"model.lock") as free:
        if not free:
            return
    subprocess.Popen([sys.executable,"-B","-m","learning.worker"],cwd=ROOT,
                     stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                     creationflags=HIDDEN,start_new_session=os.name!="nt")


if __name__=="__main__":
    path=location(WORKSPACE)
    try:
        state=run(path,WORKSPACE,background=True)
    except Exception as err:
        state={"error":type(err).__name__}
    if path.parent.exists():
        (path.parent/"last-worker.json").write_text(json.dumps(state),encoding="utf8")
