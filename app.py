"""APIForge: a local, dependency-free API testing and monitoring workspace."""
import argparse
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

ROOT = Path(__file__).resolve().parent
MAX_BODY = 128 * 1024
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def origin(url):
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("Use an HTTP(S) URL without embedded credentials.")
    port = p.port or (443 if p.scheme == "https" else 80)
    return (p.scheme, p.hostname.lower(), port)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Workspace:
    def __init__(self, db_path, base_url, extra_origins=()):
        self.db_path = str(db_path)
        self.base_url = base_url.rstrip("/")
        self.local_origin = origin(self.base_url)
        self.allowed = {origin(u.strip()) for u in extra_origins if u.strip()}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
              id INTEGER PRIMARY KEY, created TEXT, method TEXT, url TEXT,
              status INTEGER, duration INTEGER, passed INTEGER, checks TEXT, source TEXT
            );
            CREATE TABLE IF NOT EXISTS monitors (
              id INTEGER PRIMARY KEY, name TEXT, config TEXT, interval INTEGER,
              enabled INTEGER DEFAULT 1, next_run REAL, last_run TEXT
            );
            """)
    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()
    def validate(self, cfg):
        if not isinstance(cfg, dict):
            raise ValueError("Invalid request configuration.")
        method = str(cfg.get("method", "GET")).upper()
        if method not in METHODS:
            raise ValueError("Unsupported HTTP method.")
        url = str(cfg.get("url", "")).strip()
        if url.startswith("/mock/"):
            url = self.base_url + url
        p = urlsplit(url)
        o = origin(url)
        if p.fragment:
            raise ValueError("URL fragments are not supported.")
        if o == self.local_origin and not p.path.startswith("/mock/"):
            raise ValueError("Local requests are limited to /mock/ routes.")
        if o != self.local_origin and o not in self.allowed:
            raise ValueError("Origin not authorized. Use a built-in mock or configure your own endpoint.")
        body = cfg.get("body", "")
        if not isinstance(body, str) or len(body.encode()) > MAX_BODY:
            raise ValueError("Request body must be text and at most 128 KB.")
        headers = cfg.get("headers", {})
        if not isinstance(headers, dict) or len(headers) > 20:
            raise ValueError("Headers must be a JSON object with at most 20 entries.")
        clean_headers = {}
        for k, v in headers.items():
            if not isinstance(k, str) or not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9-]+", k) or "\r" in v or "\n" in v:
                raise ValueError("Invalid header.")
            if k.lower() not in {"accept", "content-type", "x-test-id"}:
                raise ValueError("Only Accept, Content-Type and X-Test-Id are allowed in this MVP.")
            clean_headers[k] = v
        expected = cfg.get("expected_status", 200)
        latency = cfg.get("max_ms", 1000)
        try:
            expected = int(expected)
            latency = int(latency)
        except (ValueError, TypeError):
            raise ValueError("Status and latency must be integers.")
        if not 100 <= expected <= 599 or not 1 <= latency <= 30000:
            raise ValueError("Check status (100–599) and latency (1–30000 ms).")
        contains = str(cfg.get("contains", ""))
        if len(contains) > 1000:
            raise ValueError("Body assertion is too long.")
        return {"method":method, "url":url, "body":body, "headers":clean_headers,
                "expected_status":expected, "max_ms":latency, "contains":contains}
    def run(self,cfg,source="manual"):
        cfg = self.validate(cfg)
        start = time.perf_counter()
        status, content, error, headers = None, "", None, {}
        request = Request(cfg["url"], data=cfg["body"].encode() if cfg["body"] else None,
                          headers=cfg["headers"], method=cfg["method"])
        try:
            try:
                response = self.opener.open(request, timeout=5)
            except HTTPError as e:
                response = e
            with response:
                status = response.code
                headers = dict(response.headers)
                raw = response.read(MAX_BODY + 1)
                content = raw[:MAX_BODY].decode("utf-8", errors="replace")
                if len(raw) > MAX_BODY:
                    error = "Response exceeded 128 KB; truncated."
        except (URLError, TimeoutError, OSError) as e:
            error = str(e)
        elapsed = round((time.perf_counter()-start)*1000)
        checks = [
            {"name":"Expected status", "passed":status == cfg["expected_status"], "detail":f'{status or "No response"} / {cfg["expected_status"]}'},
            {"name":"Response time", "passed":status is not None and elapsed <= cfg["max_ms"], "detail":f'{elapsed} ms / {cfg["max_ms"]} ms'},
        ]
        if cfg["contains"]:
            checks.append({"name":"Body contains", "passed":cfg["contains"] in content, "detail":"Match" if cfg["contains"] in content else "Not found"})
        passed = not error and all(c["passed"] for c in checks)
        p = urlsplit(cfg["url"])
        sanitized_url = urlunsplit((p.scheme,p.netloc,p.path,"",""))
        with self.connect() as db:
            cur=db.execute("INSERT INTO runs(created,method,url,status,duration,passed,checks,source) VALUES(?,?,?,?,?,?,?,?)",
                (stamp(),cfg["method"],sanitized_url,status,elapsed,int(passed),json.dumps(checks),source))
            ident = cur.lastrowid
        return {"id":ident,"status":status,"duration":elapsed,"body":content,"headers":headers,"checks":checks,"passed":passed,"error":error}
    def history(self):
        with self.connect() as db:
            rows=db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(r,checks=json.loads(r["checks"]),passed=bool(r["passed"])) for r in rows]
    def monitors(self):
        with self.connect() as db:
            rows=db.execute("SELECT * FROM monitors ORDER BY id DESC").fetchall()
        return [{"id":r["id"],"name":r["name"],"method":json.loads(r["config"])["method"],
                 "url":json.loads(r["config"])["url"],"interval":r["interval"],"enabled":bool(r["enabled"]),
                 "last_run":r["last_run"],"next_run":r["next_run"]} for r in rows]
    def add_monitor(self,data):
        cfg=self.validate(data["request"])
        if cfg["method"] not in ("GET","HEAD"):
            raise ValueError("Recurring checks are limited to GET and HEAD.")
        if cfg["headers"] or cfg["body"] or urlsplit(cfg["url"]).query:
            raise ValueError("Monitors cannot persist headers, bodies or query strings.")
        name=str(data.get("name","")).strip()
        if not name or len(name)>80: raise ValueError("Enter a monitor name (1–80 characters).")
        interval=int(data.get("interval",60))
        if not 30<=interval<=86400: raise ValueError("Interval must be 30–86400 seconds.")
        with self.connect() as db:
            if db.execute("SELECT COUNT(*) FROM monitors").fetchone()[0]>=20:
                raise ValueError("Maximum of 20 monitors.")
            db.execute("INSERT INTO monitors(name,config,interval,enabled,next_run) VALUES(?,?,?,1,?)",
                       (name,json.dumps(cfg),interval,time.time()))
    def change_monitor(self,ident,action):
        with self.connect() as db:
            if action=="delete":
                db.execute("DELETE FROM monitors WHERE id=?",(ident,))
            elif action=="toggle":
                db.execute("UPDATE monitors SET enabled=1-enabled,next_run=? WHERE id=?",(time.time(),ident))
            else: raise ValueError("Unknown action.")
    def tick(self):
        with self.connect() as db:
            rows=db.execute("SELECT * FROM monitors WHERE enabled=1 AND next_run<=?",(time.time(),)).fetchall()
        for row in rows:
            try: self.run(json.loads(row["config"]),source=f'monitor:{row["id"]}')
            except (ValueError,OSError): pass
            with self.connect() as db:
                db.execute("UPDATE monitors SET last_run=?,next_run=? WHERE id=?",
                           (stamp(),time.time()+row["interval"],row["id"]))

def handler(workspace):
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,body,content_type="application/json; charset=utf-8"):
            if isinstance(body,(dict,list)): body=json.dumps(body).encode()
            if isinstance(body,str): body=body.encode()
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            if self.command!="HEAD": self.wfile.write(body)
        def payload(self):
            n=int(self.headers.get("Content-Length","0"))
            if not 0<=n<=MAX_BODY: raise ValueError("Invalid body size.")
            return json.loads(self.rfile.read(n) or b"{}")
        def serve(self):
            try:
                path=urlsplit(self.path).path
                if self.headers.get("Host") != urlsplit(workspace.base_url).netloc:
                    return self.send(403,{"error":"Invalid host. Use the address printed by APIForge."})
                if path=="/mock/health": return self.send(200,{"status":"ok","service":"api-forge-demo","version":"1.0"})
                if path=="/mock/items": return self.send(200,{"items":[{"id":1,"name":"Notebook"},{"id":2,"name":"Desk lamp"}],"total":2})
                if path=="/mock/error": return self.send(503,{"error":"Service temporarily unavailable"})
                if path=="/mock/slow":
                    time.sleep(1.2)
                    return self.send(200,{"status":"ok","delay_ms":1200})
                if path=="/mock/echo": 
                    return self.send(200,{"received": self.payload()} if self.command in ("POST","PUT","PATCH") else {"method":self.command})
                # Reject unrelated cross-origin mutations. This app is local-only.
                if self.command in ("POST","DELETE") and self.headers.get("Origin") not in (None,workspace.base_url):
                    return self.send(403,{"error":"Invalid origin."})
                if path=="/api/run" and self.command=="POST":
                    return self.send(200,workspace.run(self.payload()))
                if path=="/api/history" and self.command=="GET": return self.send(200,workspace.history())
                if path=="/api/monitors":
                    if self.command=="GET": return self.send(200,workspace.monitors())
                    if self.command=="POST":
                        workspace.add_monitor(self.payload())
                        return self.send(201,{"ok":True})
                m=re.fullmatch(r"/api/monitors/(\d+)/(toggle|delete)",path)
                if m and self.command=="POST":
                    workspace.change_monitor(int(m[1]),m[2])
                    return self.send(200,{"ok":True})
                if path=="/api/config": return self.send(200,{"base_url":workspace.base_url})
                if path in ("/","/app.js","/style.css") and self.command=="GET":
                    file={"/":"index.html","/app.js":"app.js","/style.css":"style.css"}[path]
                    mime={".html":"text/html",".js":"text/javascript",".css":"text/css"}[Path(file).suffix]
                    return self.send(200,(ROOT/"static"/file).read_bytes(),mime+"; charset=utf-8")
                return self.send(404,{"error":"Route not found."})
            except (ValueError,KeyError,TypeError) as e:
                return self.send(400,{"error":str(e)})
            except (BrokenPipeError,ConnectionResetError): return
        do_GET=do_POST=do_PUT=do_PATCH=do_DELETE=do_HEAD=do_OPTIONS=serve
        def log_message(self,format,*args): pass
    return Handler

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--db",default=str(ROOT/"data"/"apiforge.db"))
    args=parser.parse_args()
    Path(args.db).parent.mkdir(parents=True,exist_ok=True)
    workspace=Workspace(args.db,f"http://127.0.0.1:{args.port}",os.getenv("APIFORGE_ALLOWED_ORIGINS","").split(","))
    server=ThreadingHTTPServer(("127.0.0.1",args.port),handler(workspace))
    stop=threading.Event()
    def monitor_loop():
        while not stop.wait(1):
            workspace.tick()
    threading.Thread(target=monitor_loop,daemon=True).start()
    print(f"APIForge is running at {workspace.base_url}",flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: stop.set(); server.server_close()
if __name__=="__main__": main()
