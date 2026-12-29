"""Opt-in live HTTP smoke test. Start APIForge first on 127.0.0.1:8765."""
import json
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8765"

def get(path):
    with urlopen(BASE + path, timeout=10) as res:
        return res.status, res.read()

def post(path, payload):
    r = Request(BASE + path, method="POST", headers={"Content-Type":"application/json"}, data=json.dumps(payload).encode())
    with urlopen(r, timeout=10) as res:
        return res.status, json.load(res)

assert get("/")[0] == 200
assert get("/style.css")[0] == 200
assert get("/app.js")[0] == 200
assert json.loads(get("/mock/health")[1])["status"] == "ok"
status, run = post("/api/run", {"url":"/mock/health","expected_status":200})
assert status == 200 and run["passed"]
assert json.loads(get("/api/history")[1])[0]["id"] == run["id"]
print("Live HTTP smoke checks passed.")
