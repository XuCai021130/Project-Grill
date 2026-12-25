"""SQLite 存储。所有数据（包括上传的文件）都在 data/grill.db 一个文件里，备份时拷走它就行。

现在只有一个 admin，但每个项目都记着属于哪个用户，查询也都带上用户，以后加账户不用改表。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

# 每一项是一次升级，只往后加，不改前面的；数据库自己记着升到了第几项（user_version）
MIGRATIONS = [
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    );
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at REAL NOT NULL
    );
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        role TEXT NOT NULL,
        jd TEXT NOT NULL,
        note TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX projects_by_user ON projects(user_id, updated_at);
    CREATE TABLE project_files (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('zip', 'doc')),
        size INTEGER NOT NULL,
        data BLOB NOT NULL
    );
    CREATE INDEX files_by_project ON project_files(project_id);
    """,
    # 报告、整理好的材料、待确认的答案。两个 sig 是生成时材料和答案的指纹，对不上就说明报告旧了
    """
    ALTER TABLE project_files ADD COLUMN sha TEXT NOT NULL DEFAULT '';
    CREATE TABLE briefs (
        project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        material_sig TEXT NOT NULL,
        data TEXT NOT NULL
    );
    CREATE TABLE reports (
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        content TEXT NOT NULL,
        cards TEXT NOT NULL,
        input_sig TEXT NOT NULL,
        confirmed_sig TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (project_id, kind)
    );
    CREATE TABLE confirmed (
        id INTEGER PRIMARY KEY,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        UNIQUE (project_id, question)
    );
    """,
]

PROJECT_FIELDS = ("name", "description", "role", "jd", "note")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("PRAGMA journal_mode = WAL")       # 写的时候不挡着读
            done = c.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[done:], done + 1):
            with self.connect() as c:
                c.executescript(f"BEGIN;{sql};PRAGMA user_version = {i};COMMIT;")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """一次请求一个连接：成功就提交，出错就全部撤回。"""
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            with c:
                yield c
        finally:
            c.close()


# ---------------- 用户和登录 ----------------
def ensure_user(c: sqlite3.Connection, username: str) -> int:
    c.execute("INSERT OR IGNORE INTO users (username, created_at) VALUES (?, ?)", (username, now()))
    return c.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()["id"]


def add_session(c: sqlite3.Connection, token_hash: str, user_id: int, expires_at: float,
                current: float) -> None:
    c.execute("DELETE FROM sessions WHERE expires_at < ?", (current,))
    c.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash, user_id, expires_at))


def session_user(c: sqlite3.Connection, token_hash: str, current: float) -> sqlite3.Row | None:
    return c.execute(
        "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?", (token_hash, current)).fetchone()


def delete_session(c: sqlite3.Connection, token_hash: str) -> None:
    c.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


# ---------------- 项目 ----------------
def list_projects(c: sqlite3.Connection, user_id: int) -> list[dict]:
    rows = c.execute(
        "SELECT p.id, p.name, p.role, p.jd <> '' AS has_jd, length(p.description) AS chars, "
        "(SELECT count(*) FROM project_files f WHERE f.project_id = p.id) AS files, "
        "EXISTS (SELECT 1 FROM reports r WHERE r.project_id = p.id) AS has_report, "
        "p.created_at, p.updated_at FROM projects p WHERE p.user_id = ? "
        "ORDER BY p.updated_at DESC, p.id DESC", (user_id,)).fetchall()
    return [{**dict(r), "has_jd": bool(r["has_jd"]), "has_report": bool(r["has_report"])} for r in rows]


def get_project(c: sqlite3.Connection, user_id: int, project_id: int) -> dict | None:
    row = c.execute(
        f"SELECT id, {', '.join(PROJECT_FIELDS)}, created_at, updated_at FROM projects "
        "WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
    if row is None:
        return None
    files = c.execute("SELECT id, name, kind, size FROM project_files WHERE project_id = ? "
                      "ORDER BY id", (project_id,)).fetchall()
    return {**dict(row), "files": [dict(f) for f in files]}


def create_project(c: sqlite3.Connection, user_id: int, fields: dict[str, str]) -> int:
    t = now()
    cur = c.execute(
        f"INSERT INTO projects (user_id, {', '.join(PROJECT_FIELDS)}, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (user_id, *(fields[k] for k in PROJECT_FIELDS), t, t))
    return cur.lastrowid


def update_project(c: sqlite3.Connection, project_id: int, fields: dict[str, str]) -> None:
    c.execute(f"UPDATE projects SET {', '.join(k + ' = ?' for k in PROJECT_FIELDS)}, "
              "updated_at = ? WHERE id = ?", (*(fields[k] for k in PROJECT_FIELDS), now(), project_id))


def delete_project(c: sqlite3.Connection, user_id: int, project_id: int) -> bool:
    return c.execute("DELETE FROM projects WHERE id = ? AND user_id = ?",
                     (project_id, user_id)).rowcount > 0


def add_file(c: sqlite3.Connection, project_id: int, name: str, kind: str, data: bytes) -> None:
    c.execute("INSERT INTO project_files (project_id, name, kind, size, data, sha) VALUES (?, ?, ?, ?, ?, ?)",
              (project_id, name, kind, len(data), data, hashlib.sha256(data).hexdigest()))


def remove_file(c: sqlite3.Connection, project_id: int, file_id: int) -> None:
    c.execute("DELETE FROM project_files WHERE id = ? AND project_id = ?", (file_id, project_id))


def file_data(c: sqlite3.Connection, project_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT name, kind, data FROM project_files WHERE project_id = ? ORDER BY id",
                     (project_id,)).fetchall()


# ---------------- 报告 ----------------
def _sig(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


@dataclass
class ReportSource:
    """生成报告要用的东西，和它们的指纹。"""
    description: str
    note: str
    role: str
    jd: str
    confirmed: list[tuple[str, str]]
    material_sig: str        # 描述、文件、补充说明：变了才需要重新读代码
    input_sig: str           # 再加上岗位和 JD
    confirmed_sig: str


def project_exists(c: sqlite3.Connection, project_id: int) -> bool:
    return c.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is not None


def report_source(c: sqlite3.Connection, project_id: int) -> ReportSource | None:
    p = c.execute("SELECT description, note, role, jd FROM projects WHERE id = ?", (project_id,)).fetchone()
    if p is None:
        return None
    files = c.execute("SELECT id, name, sha FROM project_files WHERE project_id = ? ORDER BY id", (project_id,))
    material = _sig(p["description"], p["note"], [[f["name"], f["sha"] or f["id"]] for f in files])
    answers = [(r["question"], r["answer"]) for r in list_confirmed(c, project_id)]
    return ReportSource(**dict(p), confirmed=answers, material_sig=material,
                        input_sig=_sig(material, p["role"], p["jd"]), confirmed_sig=_sig(answers))


def get_brief(c: sqlite3.Connection, project_id: int, material_sig: str) -> dict | None:
    r = c.execute("SELECT data FROM briefs WHERE project_id = ? AND material_sig = ?",
                  (project_id, material_sig)).fetchone()
    return json.loads(r["data"]) if r else None


def save_brief(c: sqlite3.Connection, project_id: int, material_sig: str, data: dict) -> None:
    c.execute("INSERT OR REPLACE INTO briefs VALUES (?, ?, ?)",
              (project_id, material_sig, json.dumps(data, ensure_ascii=False)))


def save_report(c: sqlite3.Connection, project_id: int, kind: str, content: str, cards: list[dict],
                source: ReportSource) -> None:
    c.execute("INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?, ?)",
              (project_id, kind, content, json.dumps(cards, ensure_ascii=False),
               source.input_sig, source.confirmed_sig, now()))


def list_reports(c: sqlite3.Connection, project_id: int) -> dict[str, dict]:
    """stale：材料或目标改过（input），或者补了新的答案（confirmed）；空的就是最新的。"""
    source = report_source(c, project_id)
    out = {}
    for r in c.execute("SELECT * FROM reports WHERE project_id = ?", (project_id,)):
        stale = ("input" if r["input_sig"] != source.input_sig else
                 # 八股不受答案影响
                 "confirmed" if r["confirmed_sig"] != source.confirmed_sig and r["kind"] != "grill_q" else "")
        out[r["kind"]] = {"content": r["content"], "cards": json.loads(r["cards"]),
                          "created_at": r["created_at"], "stale": stale}
    return out


def list_confirmed(c: sqlite3.Connection, project_id: int) -> list[dict]:
    rows = c.execute("SELECT question, answer FROM confirmed WHERE project_id = ? ORDER BY id", (project_id,))
    return [dict(r) for r in rows]


def set_confirmed(c: sqlite3.Connection, project_id: int, question: str, answer: str) -> None:
    """答案留空就是撤回。"""
    if answer:
        c.execute("INSERT INTO confirmed (project_id, question, answer) VALUES (?, ?, ?) "
                  "ON CONFLICT (project_id, question) DO UPDATE SET answer = excluded.answer",
                  (project_id, question, answer))
    else:
        c.execute("DELETE FROM confirmed WHERE project_id = ? AND question = ?", (project_id, question))
