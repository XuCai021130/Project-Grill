"""登录。用户名和密码写在 .env，不进数据库；浏览器里只存一个随机口令（cookie）。"""
from __future__ import annotations

import hashlib
import secrets
import time
from collections import deque

from fastapi import HTTPException, Request, Response

from . import db
from .settings import ServerSettings

COOKIE = "grill_session"
SESSION_SECONDS = 30 * 24 * 3600
MAX_FAILS, FAIL_WINDOW = 5, 60      # 一分钟内错 5 次，就先歇一会儿


class Auth:
    def __init__(self, settings: ServerSettings, database: db.Database):
        self.settings = settings
        self.db = database
        self._fails: deque[float] = deque(maxlen=MAX_FAILS)

    def _hash(self, token: str) -> str:
        # 掺进密码：.env 里换了密码，以前的登录就全部失效；数据库泄露也拿不到能用的口令
        return hashlib.sha256(f"{token}\0{self.settings.admin_password}".encode()).hexdigest()

    def login(self, username: str, password: str, request: Request, response: Response) -> str:
        s = self.settings
        if not s.admin_password:
            raise HTTPException(503, "还没有设置登录密码。在 .env 里填好 ADMIN_PASSWORD，再重新启动。")
        t = time.time()
        if len(self._fails) == MAX_FAILS and t - self._fails[0] < FAIL_WINDOW:
            raise HTTPException(429, "试错太多次了，等一分钟再试。")
        ok = (secrets.compare_digest(username.strip().encode(), s.admin_username.encode())
              & secrets.compare_digest(password.encode(), s.admin_password.encode()))
        if not ok:
            self._fails.append(t)
            raise HTTPException(401, "用户名或密码不对。")
        self._fails.clear()
        token = secrets.token_urlsafe(32)
        with self.db.connect() as c:
            db.add_session(c, self._hash(token), db.ensure_user(c, s.admin_username),
                           t + SESSION_SECONDS, t)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            samesite="strict", secure=request.url.scheme == "https")
        return s.admin_username

    def logout(self, request: Request, response: Response) -> None:
        if token := request.cookies.get(COOKIE):
            with self.db.connect() as c:
                db.delete_session(c, self._hash(token))
        response.delete_cookie(COOKIE)

    def current_user(self, request: Request) -> dict:
        """需要登录的接口都依赖它。"""
        if token := request.cookies.get(COOKIE):
            with self.db.connect() as c:
                if user := db.session_user(c, self._hash(token), time.time()):
                    return dict(user)
        raise HTTPException(401, "请先登录。")
