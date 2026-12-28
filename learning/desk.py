"""Short-lived, loopback-only personal memory review. No external resources or request logs."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import time
import webbrowser

from . import review
from .history import forget_source
from .bridge import hint
from .release import ROOT
from .automatic import advice,sensitive
from spec.reference import require


def handle(path,space,body):
    op=body["op"]
    from .insights import cue_hint,edit,view
    if op=="card":
        require(type(body["id"]) is int and body["id"]>0,"bad card")
        rows=view(path,space,body["id"],proof=True)
        require(rows,"no card")
        return rows[0]
    if op=="change-card":
        require(type(body["id"]) is int and type(body["version"]) is int and body.get("confirm") is True,"bad change")
        edit(path,space,body["id"],body["version"],body["action"],body.get("summary"))
        return {"ok":True}
    if op=="list":
        return review.overview(path,space)
    if op=="evidence":
        return review.evidence(path,space,body["id"])
    if op=="history":
        return review.history_page(path,space,body["query"],body["page"])
    if op=="preview":
        prompt=body["prompt"]
        require(isinstance(prompt,str) and 1<=len(prompt)<=500,"invalid preview")
        now=int(time.time())
        from .history import recall_hint
        if sensitive(prompt):
            return {"text":"这句话可能包含敏感内容或有不记录的要求，跳过预览。"}
        legacy=hint(prompt,path,space,now)
        extra=""
        if not (path.parent/"learning.paused").exists():
            extra=advice(path,space,prompt,Path.cwd(),ROOT,now) or cue_hint(path,space,prompt,ROOT) or recall_hint(path,space,prompt,ROOT)
        return {"text":"\n".join(t for t in [legacy,extra] if t)}
    if op in ("forget","erase-source"):
        require(body.get("confirm") is True,"confirmation required")
    if op=="erase-source":
        require(type(body["id"]) is int,"bad source")
        forget_source(path,space,body["id"],int(time.time()))
    else:
        review.update(path,space,op,body["id"],body["epoch"],body.get("text"))
    return {"ok":True}


class Desk(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=False

    def __init__(self,path,space):
        super().__init__(("127.0.0.1",0),Handler)
        self.path=path
        self.space=space
        self.host="127.0.0.1:"+str(self.server_port)
        self.origin="http://"+self.host
        self.token=secrets.token_urlsafe(32)
        self.url=self.origin+"/#"+self.token
        self.deadline=time.monotonic()+900
        self.timeout=.5
        self.done=False

    def get_request(self):
        conn,addr=super().get_request()
        conn.settimeout(5)
        return conn,addr

    def handle_error(self,*args):
        pass

    def serve(self):
        while not self.done and time.monotonic()<self.deadline:
            try:
                self.handle_request()
            except (OSError,ValueError):
                if self.fileno()<0:
                    break
                raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,payload,html=False,nonce=None):
        raw=payload if html else json.dumps(payload,ensure_ascii=False).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type",("text/html" if html else "application/json")+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy",
                         f"default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length",str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path!="/" or self.headers.get("Host")!=self.server.host:
            return self.reply(404,{})
        nonce=secrets.token_hex(16)
        raw=Path(__file__).with_name("desk.html").read_bytes().replace(b"@@NONCE@@",nonce.encode())
        self.reply(200,raw,True,nonce)

    def do_POST(self):
        srv=self.server
        if (self.path!="/api" or self.headers.get("Host")!=srv.host
            or self.headers.get("Origin")!=srv.origin or self.headers.get_content_type()!="application/json"
            or not secrets.compare_digest(self.headers.get("X-Desk","").encode(),srv.token.encode())):
            return self.reply(403,{})
        try:
            size=int(self.headers.get("Content-Length","0"))
            require(0<size<=8192,"bad body")
            body=json.loads(self.rfile.read(size))
            require(isinstance(body,dict),"bad message")
            if body.get("op")=="exit":
                srv.done=True
                return self.reply(200,{"ok":True})
            result=handle(srv.path,srv.space,body)
            srv.deadline=time.monotonic()+900
            self.reply(200,result)
        except (OSError,ImportError,TypeError,ValueError,AttributeError,KeyError,
                sqlite3.Error,OverflowError,RecursionError):
            self.reply(409,{"error":"无法完成。请刷新清单，检查版本、输入或工作空间。"})


def open_desk(path,space):
    with Desk(path,space) as srv:
        print("仅本机可用。空闲 15 分钟或点退出后关闭。",flush=True)
        if not webbrowser.open(srv.url):
            print("请在本机打开以下临时网址，不要分享。\n"+srv.url,flush=True)
        try:
            srv.serve()
        except KeyboardInterrupt:
            pass
