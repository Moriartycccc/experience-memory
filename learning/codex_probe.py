"""Optional offline smoke test for the Codex CLI. Uses synthetic input only."""
from pathlib import Path
import queue, json, os, threading, tempfile, subprocess, sys, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .context import dispatch
from .release import ROOT

root=ROOT
def run(model_input):
    seen=queue.Queue()
    class Server(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            self.send_error(404)
        def do_POST(self):
            payload=self.rfile.read(int(self.headers["content-length"]))
            if self.headers.get("content-encoding")=="zstd":
                import zstandard
                payload=zstandard.ZstdDecompressor().decompress(payload,max_output_size=5000000)
            req=json.loads(payload)
            texts=[p.get('text','') for m in req['input'] if m.get("role")=="user" for p in m.get('content',[])]
            seen.put(texts)
            item=dict(type="message",id="msg_experience",role="assistant",status="completed",content=[dict(type="output_text",text="local-ok",annotations=[])])
            response=dict(id="resp_mock",object="response",status="completed",model="test-experience",output=[item])
            frames=[dict(type="response.created",response=dict(response,status="in_progress",output=[])),dict(type="response.output_item.added",output_index=0,item=dict(item,content=[],status="in_progress")),dict(type="response.output_text.delta",delta="local-ok",item_id=item['id'],output_index=0,content_index=0),dict(type="response.output_item.done",output_index=0,item=item),dict(type="response.completed",response=response)]
            stream=''.join('event: '+e['type']+'\ndata: '+json.dumps(e)+'\n\n' for e in frames).encode()
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream')
            self.send_header('Content-Length',str(len(stream)))
            self.end_headers()
            self.wfile.write(stream)
    with ThreadingHTTPServer(("127.0.0.1",0),Server) as srv, tempfile.TemporaryDirectory() as folder:
        place=Path(folder)
        (place/'home').mkdir()
        (place/'project').mkdir()
        env={k:v for k,v in os.environ.items() if k.lower() in ('path','systemroot','windir','temp','tmp','pathext','comspec','appdata','localappdata','userprofile','programfiles','programdata','homedrive','homepath')}
        env.update(CODEX_HOME=str(place/'home'),NO_PROXY="127.0.0.1,localhost",RUST_LOG="error")
        subprocess.run(["git","init","-q"],cwd=place/"project",check=True,env=env)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            cfg=(f'model_provider="localtest"\nmodel="test-experience"\n[model_providers.localtest]\nname="LocalTest"\nbase_url="http://127.0.0.1:{srv.server_port}/v1"\nwire_api="responses"\nrequires_openai_auth=false\n')
            (place/'home'/'config.toml').write_text(cfg,encoding="utf8")
            res=subprocess.run([shutil.which("codex.exe") or shutil.which("codex") or "codex","exec","--ephemeral","-s","read-only","-"],cwd=place/"project",env=env,input=model_input,capture_output=True,timeout=35)
            if res.returncode or seen.empty() or b"local-ok" not in res.stdout:
                raise RuntimeError("local Codex request failed")
            texts=seen.get()
            if not any(model_input.decode("utf8").strip() in t for t in texts):
                raise AssertionError("adapter text missing from model request")
            return texts
        finally:
            srv.shutdown()

def verify():
    """Run three fresh clients against a local stub without personal configuration."""
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/"session.db"
        task="整理会议纪要"
        note=dict(id="case-1",episode="sample-a",task=task,facet="layout",at=10,
                  text="以后先列决定事项，再列待办。")
        changed="以后先写未解决的问题。"
        prompt="请整理会议记录。"
        def check(expected, excluded):
            prepared=subprocess.run([sys.executable,"-B","-m","learning.bridge","prepare",
                         "--workspace","fixture","--db",str(path),"--include-notes"],
                         input=prompt.encode(),cwd=root,capture_output=True,check=True,timeout=10).stdout
            text=" ".join(run(prepared))
            if expected not in text or any(phrase in text for phrase in excluded):
                raise AssertionError("expected only the currently valid instruction")
        first=dispatch(path,"fixture","remember",note,11)
        check(note["text"],[changed])
        dispatch(path,"fixture","correct",dict(note,id="case-2",episode="sample-b",at=12,
                 revision=first["revision"],text=changed),12)
        check(changed,[note["text"]])
        dispatch(path,"fixture","forget",dict(episode="sample-b"),13)
        check(prompt,[note["text"],changed,"[项目经验参考]"])
        return dict(codex_processes=3,endpoint="loopback",remember=True,correct=True,forget=True)


if __name__=="__main__":
    print(json.dumps(verify()))
