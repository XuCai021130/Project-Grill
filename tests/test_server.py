"""后端自测：登录、项目增删改查、安全检查。用临时数据库，不碰真实数据，也不调用模型。"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from server import db
from server.main import create_app
from server.settings import ServerSettings

DESC = "千言 · AI 智能助手\n项目介绍：Hit@1 0.47→0.69"


def settings(password="pw-中文-1", **kw) -> ServerSettings:
    kw.setdefault("data_dir", Path(tempfile.mkdtemp()))
    kw.setdefault("web_dir", Path(tempfile.mkdtemp()))
    return ServerSettings(admin_password=password, **kw)


def client(s: ServerSettings, login=True, llm=None) -> TestClient:
    c = TestClient(create_app(s, llm and (lambda: (llm, llm))), base_url="http://localhost")
    if login:
        r = c.post("/api/login", json={"username": "admin", "password": s.admin_password})
        assert r.status_code == 200, r.text
    return c


def make_zip(**files) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "/").replace("_dot_", "."), text)
    return buf.getvalue()


def test_login():
    s = settings()
    c = client(s, login=False)
    for method, url in [("get", "/api/me"), ("get", "/api/projects"), ("post", "/api/projects"),
                        ("get", "/api/projects/1"), ("put", "/api/projects/1"), ("delete", "/api/projects/1")]:
        assert getattr(c, method)(url).status_code == 401, (method, url)
    assert c.post("/api/login", json={"username": "admin", "password": "错"}).status_code == 401
    assert c.post("/api/login", json={"username": "别人", "password": s.admin_password}).status_code == 401
    r = c.post("/api/login", json={"username": " admin ", "password": s.admin_password})
    cookie = r.headers["set-cookie"].lower()
    assert r.json() == {"username": "admin"} and "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/me").json() == {"username": "admin"}

    # 重启后还记得登录；数据库里没有口令和密码的原文
    token = c.cookies["grill_session"]
    raw = b"".join(p.read_bytes() for p in s.data_dir.iterdir())
    assert token.encode() not in raw and s.admin_password.encode() not in raw
    again = client(s, login=False)
    again.cookies.set("grill_session", token)
    assert again.get("/api/me").status_code == 200
    # .env 里换了密码：旧登录失效
    changed = client(settings("新密码", data_dir=s.data_dir), login=False)
    changed.cookies.set("grill_session", token)
    assert changed.get("/api/me").status_code == 401

    assert c.post("/api/logout").status_code == 204
    again.cookies.set("grill_session", token)
    assert again.get("/api/me").status_code == 401            # 退出后，旧口令不能再用

    # 没设密码：不许登录，也不能用空密码混进去
    empty = client(settings(""), login=False)
    r = empty.post("/api/login", json={"username": "admin", "password": ""})
    assert r.status_code == 503 and "ADMIN_PASSWORD" in r.json()["detail"]

    # 连错 5 次就锁一会儿，这时密码对也不行
    c = client(s, login=False)
    codes = [c.post("/api/login", json={"username": "admin", "password": "错"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert c.post("/api/login", json={"username": "admin", "password": s.admin_password}).status_code == 429
    print("   login ok")


def test_guard():
    c = client(settings())
    assert c.post("/api/projects", data={"description": DESC}, headers={"origin": "http://evil.com"}).status_code == 403
    assert c.post("/api/projects", data={"description": DESC}, headers={"origin": "http://localhost"}).status_code == 201
    assert c.get("/api/projects", headers={"host": "evil.com"}).status_code == 400
    r = c.get("/api/projects")
    assert "script-src" not in r.headers["content-security-policy"] and "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert c.get("/api/nothing").status_code == 404
    print("   guard ok")


def test_projects():
    s = settings()
    c = client(s)
    assert c.get("/api/projects").json() == []
    assert c.post("/api/projects", data={"description": "  "}).status_code == 400

    r = c.post("/api/projects", data={"description": "千言 · AI 智能助手\r\n第二行", "role": "Agent 开发", "jd": "熟悉 Kafka"})
    p = r.json()
    assert r.status_code == 201 and p["name"] == "千言 · AI 智能助手" and p["description"].endswith("手\n第二行")
    assert p["files"] == [] and p["jd"] == "熟悉 Kafka"

    code = make_zip(app__main_dot_py="print(1)", app__README_dot_md="# 校园二手平台\n介绍")
    files = [("files", ("../../code.zip", code)), ("files", ("简历.md", "用了 Kafka".encode("gbk")))]
    q = c.post("/api/projects", data={"note": "校招"}, files=files).json()
    assert q["name"] == "用了 Kafka" and [(f["name"], f["kind"]) for f in q["files"]] == [("code.zip", "zip"), ("简历.md", "doc")]
    assert c.post("/api/projects", files=files[:1]).json()["name"] == "校园二手平台"
    assert c.post("/api/projects", files=[("files", ("my-app.zip", make_zip(a_dot_py="1")))]).json()["name"] == "my-app"

    got = c.get("/api/projects").json()
    assert len(got) == 4 and {x["id"]: x["files"] for x in got}[q["id"]] == 2 and "description" not in got[0]
    assert [x["has_jd"] for x in got if x["id"] == p["id"]] == [True]

    # 修改：换掉压缩包、保留文档，名字清空就重新猜
    zip_id = q["files"][0]["id"]
    url = f"/api/projects/{q['id']}"
    new = [("files", ("new.zip", code))]
    assert c.put(url, data={"name": "x"}, files=new).status_code == 400                # 不能有两个压缩包
    assert len(c.get(url).json()["files"]) == 2                                        # 失败了就什么都不变
    r = c.put(url, data={"name": "新名字", "role": "后端", "remove_files": [zip_id]}, files=new).json()
    assert r["name"] == "新名字" and r["note"] == "" and [f["name"] for f in r["files"]] == ["简历.md", "new.zip"]
    ids = [f["id"] for f in r["files"]]
    assert c.put(url, data={"name": "x", "remove_files": ids}).status_code == 400      # 删光了就没材料了
    assert c.put(url, data={"description": DESC, "remove_files": ids}).json()["name"] == "千言 · AI 智能助手"
    assert c.get("/api/projects").json()[0]["id"] == q["id"]                           # 刚改过的排最前
    # 不能借修改自己的项目，删掉别的项目的文件
    other = next(x["id"] for x in got if x["name"] == "my-app")
    other_file = c.get(f"/api/projects/{other}").json()["files"][0]["id"]
    c.put(url, data={"description": DESC, "remove_files": [other_file]})
    assert len(c.get(f"/api/projects/{other}").json()["files"]) == 1

    # 别人的项目看不到、改不了、删不掉
    database = db.Database(s.db_path)
    with database.connect() as conn:
        uid = db.ensure_user(conn, "同学")
        theirs = db.create_project(conn, uid, dict.fromkeys(db.PROJECT_FIELDS, "x"))
    for m in ("get", "put", "delete"):
        assert getattr(c, m)(f"/api/projects/{theirs}").status_code in (404,), m
    assert theirs not in [x["id"] for x in c.get("/api/projects").json()]

    assert c.delete(url).status_code == 204 and c.get(url).status_code == 404
    assert c.delete(f"/api/projects/{other}").status_code == 204
    with database.connect() as conn:
        left = {r[0] for r in conn.execute("SELECT DISTINCT project_id FROM project_files")}
        assert other not in left, "删项目时文件也要一起删"
    print("   projects ok")


def test_bad_files():
    c = client(settings())
    for name, data, code, word in [
        ("简历.pdf", b"%PDF", 400, "只支持"), ("code.zip", b"not a zip", 400, "打不开"),
        ("big.md", b"a" * (2 * 1024 * 1024 + 1), 413, "2 MB")]:
        r = c.post("/api/projects", files=[("files", (name, data))])
        assert r.status_code == code and word in r.json()["detail"], (name, r.text)
    two = [("files", ("a.md", b"1")), ("files", ("a.md", b"2"))]
    assert "都叫" in c.post("/api/projects", files=two).json()["detail"]
    assert c.post("/api/projects", data={"description": "长" * 200_001}).status_code in (400, 413)
    assert c.get("/api/projects").json() == []
    print("   bad files ok")


CARD = {"level": "必答", "topic": "RRF", "question": "RRF 是什么？", "points": ["按名次融合"], "anchor": "检索"}


class FakeLLM:
    """gate：关着的时候写到一半会停住，用来测刷新、停下这些中途的操作。"""

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()
        self.prompts, self.map_calls, self.broken = [], 0, ""

    def chat_stream(self, messages, temperature=None, label=""):
        p = messages[-1]["content"]
        self.prompts.append(p)
        if self.broken and self.broken in label:
            raise RuntimeError("限流")
        text = (json.dumps(CARD, ensure_ascii=False) + "\n" if "八股" in label else
                f"# {label}\n\n## 一、难点\n第 {len(self.prompts)} 次写【待你确认：阈值多少】")
        yield text[:9]
        assert self.gate.wait(10)
        yield text[9:]

    def chat_json(self, messages, temperature=None, label="", required=()):
        self.map_calls += 1
        return {"purpose": "占位", "facts": []}


def until(check, what=""):
    end = time.time() + 10
    while time.time() < end:
        if v := check():
            return v
        time.sleep(0.02)
    raise AssertionError("等不到：" + what)


def test_reports():
    s, llm = settings(), FakeLLM()
    c = client(s, llm=llm)
    pid = c.post("/api/projects", data={"description": DESC}, files=[
        ("files", ("code.zip", make_zip(README_dot_md="# 千言\n" * 6, src__app_dot_py="x = 1\n" * 6), "application/zip"))]).json()["id"]
    url = f"/api/projects/{pid}/reports"
    state = lambda: c.get(url).json()
    done = lambda: until(lambda: not state()["running"], "写完") and state()

    s0 = state()
    assert s0["reports"] == {} and not s0["running"] and s0["files"] is None
    assert c.get(url + "/live").status_code == 204                       # 没在写，浏览器就不再重连
    assert c.get(f"/api/projects/{pid}/report.md").status_code == 404
    assert c.post(url, json={"kinds": ["别的"]}).status_code == 400

    # 写到一半：能看到正在写；重复点不会开第二份；断线重连从头推，内容不缺
    llm.gate.clear()
    assert c.post(url, json={}).status_code == 202
    until(lambda: len(llm.prompts) == 3, "三份都开始")
    assert state()["running"] and c.post(url, json={}).status_code == 202 and len(llm.prompts) == 3
    threading.Timer(0.3, llm.gate.set).start()
    r = c.get(url + "/live")
    assert r.headers["content-type"].startswith("text/event-stream")
    news = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ")]
    assert news[0]["first"] and news[-1]["ended"] and sum(n["first"] for n in news) == 1
    text = "".join(n["parts"]["hard"]["text"] for n in news if "hard" in n.get("parts", {}))
    cards = [x for n in news for x in n.get("parts", {}).get("grill_q", {}).get("cards", [])]
    s1 = done()
    assert text == s1["reports"]["hard"]["content"] and cards == s1["reports"]["grill_q"]["cards"] == [CARD]
    assert {k: v["stale"] for k, v in s1["reports"].items()} == {"arch": "", "hard": "", "grill_q": ""}
    assert "src/app.py" in s1["files"]["included"] and c.get("/api/projects").json()[0]["has_report"]
    md = c.get(f"/api/projects/{pid}/report.md")
    assert "## 一、难点" in md.text and "RRF" in md.text and "attachment" in md.headers["content-disposition"]

    # 补答案：架构和难点变旧，八股不受影响；重写时答案进 prompt，代码不重读
    maps = llm.map_calls
    assert c.put(f"/api/projects/{pid}/confirmed", json={"question": "阈值多少", "answer": " 0.35 "}).status_code == 204
    s2 = state()
    assert s2["confirmed"] == [{"question": "阈值多少", "answer": "0.35"}]
    assert {k: v["stale"] for k, v in s2["reports"].items()} == {"arch": "confirmed", "hard": "confirmed", "grill_q": ""}
    c.post(url, json={"kinds": ["arch", "hard"]})
    s3 = done()
    assert "答：0.35" in llm.prompts[-1] and llm.map_calls == maps and len(llm.prompts) == 5
    assert not any(v["stale"] for v in s3["reports"].values())
    c.put(f"/api/projects/{pid}/confirmed", json={"question": "阈值多少", "answer": ""})      # 清空就是撤回
    assert state()["confirmed"] == []
    assert c.put(f"/api/projects/{pid}/confirmed", json={"question": "", "answer": "x"}).status_code == 422

    # 换岗位：三份都旧了，但代码不用重读；改文件才重读
    form = {"name": "千言", "description": DESC, "role": "后端"}
    c.put(f"/api/projects/{pid}", data=form)
    assert all(v["stale"] == "input" for v in state()["reports"].values())
    c.post(url, json={})
    done()
    assert llm.map_calls == maps
    c.put(f"/api/projects/{pid}", data=form, files=[("files", ("说明.md", b"hello\n" * 6, "text/markdown"))])
    c.post(url, json={})
    s4 = done()
    assert llm.map_calls > maps and any("说明.md" in f for f in s4["files"]["included"])

    # 中途停下、单份失败：原来的都还在
    before = s4["reports"]["hard"]["content"]
    llm.gate.clear()
    c.post(url, json={"kinds": ["hard"]})
    n = len(llm.prompts)
    until(lambda: len(llm.prompts) > n - 1 and state()["running"], "开始写")
    assert c.post(url + "/stop").status_code == 204
    llm.gate.set()
    assert done()["reports"]["hard"]["content"] == before
    llm.broken = "难点"
    c.post(url, json={"kinds": ["arch", "hard"]})
    s5 = done()
    assert s5["errors"] == {"hard": "限流"} and s5["reports"]["hard"]["content"] == before

    # 写到一半删掉项目：不报错，也不会把报告写给下一个项目
    llm.broken = ""
    llm.gate.clear()
    c.post(url, json={})
    assert c.delete(f"/api/projects/{pid}").status_code == 204
    pid2 = c.post("/api/projects", data={"description": "另一个项目"}).json()["id"]
    llm.gate.set()
    time.sleep(0.3)
    s6 = c.get(f"/api/projects/{pid2}/reports").json()
    assert s6["reports"] == {} and not s6["running"] and s6["confirmed"] == [] and s6["files"] is None

    # 没登录、没填 key
    other = client(s, login=False, llm=llm)
    for method, path in [("get", url), ("post", url), ("get", url + "/live"), ("post", url + "/stop"),
                         ("put", f"/api/projects/{pid2}/confirmed"), ("get", f"/api/projects/{pid2}/report.md")]:
        assert getattr(other, method)(path).status_code == 401, path

    def no_key():
        raise ValueError("缺少 OPENAI_API_KEY")
    bare = TestClient(create_app(s, no_key), base_url="http://localhost", cookies=dict(c.cookies))
    r = bare.post(f"/api/projects/{pid2}/reports", json={})
    assert r.status_code == 503 and ".env" in r.json()["detail"]
    print("   reports ok")


def test_upgrade():
    """第 2 步建的数据库，升级后项目还在，也能接着用。"""
    s = settings()
    path = s.data_dir / "grill.db"
    c = sqlite3.connect(path)
    c.executescript(db.MIGRATIONS[0] + """;PRAGMA user_version = 1;
        INSERT INTO users VALUES (1, 'admin', '2026-12-25');
        INSERT INTO projects VALUES (1, 1, '老项目', '描述', '', '', '', '2026-12-25', '2026-12-25');
        INSERT INTO project_files VALUES (1, 1, 'a.md', 'doc', 5, X'68656C6C6F');""")
    c.close()
    c = client(s, llm=FakeLLM())
    assert c.get("/api/projects/1").json()["files"][0]["name"] == "a.md"
    c.post("/api/projects/1/reports", json={})
    until(lambda: len(c.get("/api/projects/1/reports").json()["reports"]) == 3, "老项目也能写报告")
    print("   upgrade ok")


def test_pages():
    s = settings()
    c = client(s, login=False)
    assert "npm run build" in c.get("/").text                 # 没打包时说清楚怎么办
    (s.web_dir / "assets").mkdir()
    (s.web_dir / "index.html").write_text("<html>首页</html>", encoding="utf-8")
    (s.web_dir / "assets" / "a.js").write_text("1", encoding="utf-8")
    secret = s.web_dir.parent / "secret.txt"
    secret.write_text("机密", encoding="utf-8")
    assert "首页" in c.get("/").text and "首页" in c.get("/p/3").text      # 刷新子页面也要能打开
    r = c.get("/assets/a.js")
    assert r.text == "1" and "immutable" in r.headers["cache-control"]
    assert c.get("/assets/old.js").status_code == 404
    for path in ("/..%2fsecret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt"):
        assert "机密" not in c.get(path).text, path
    secret.unlink()
    print("   pages ok")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print(name)
            fn()
    print("ALL OK")
