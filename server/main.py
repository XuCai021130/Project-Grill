"""FastAPI 应用：/api 下是接口，其余路径交给打包好的前端页面。

这个文件不能加 from __future__ import annotations：
它把类型注解变成字符串，FastAPI 就认不出 create_app 里定义的登录依赖，
会把它当成一个普通的网址参数，登录检查不再执行。
"""
import asyncio
import json
import threading
from typing import Annotated, Callable
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from core.config import default_settings
from core.llm import make_llms
from core.reports import REPORT_ORDER, ReportBundle, bundle_to_markdown
from core.target import JobTarget

from . import db
from .auth import Auth
from .jobs import Jobs
from .materials import MB, TEXT_MAX, check_total, pick_name, read_uploads
from .settings import ServerSettings, load_settings

BODY_MAX = 100 * MB
# 页面里会显示模型写的内容，只允许加载自己的脚本，就算混进恶意代码也跑不起来
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


class LoginBody(BaseModel):
    username: str
    password: str


class GenerateBody(BaseModel):
    kinds: list[str] = REPORT_ORDER


class ConfirmBody(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(max_length=1000)


def create_app(settings: ServerSettings | None = None, llms: Callable | None = None) -> FastAPI:
    """llms 只有测试时才传，用假模型代替真的。"""
    settings = settings or load_settings()
    database = db.Database(settings.db_path)
    cfg = default_settings()
    jobs = Jobs(database, llms or (lambda: make_llms(cfg)), cfg)
    auth = Auth(settings, database)
    app = FastAPI(title="面试官请就位", docs_url=None, redoc_url=None, openapi_url=None)
    User = Annotated[dict, Depends(auth.current_user)]

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # 别的网站不能借你浏览器里的登录状态来改数据
        origin = request.headers.get("origin")
        if (request.method not in {"GET", "HEAD"} and origin
                and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"detail": "请求来源不对。"}, 403)
        size = request.headers.get("content-length", "")
        if size.isdigit() and int(size) > BODY_MAX:
            return JSONResponse({"detail": "文件太大了，全部加起来不要超过 100 MB。"}, 413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # 只认本机的地址，防止恶意网页把自己的域名指到 127.0.0.1 来读数据
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    # ---------------- 登录 ----------------
    @app.post("/api/login")
    def login(body: LoginBody, request: Request, response: Response):
        return {"username": auth.login(body.username, body.password, request, response)}

    @app.post("/api/logout", status_code=204)
    def logout(request: Request, response: Response):
        auth.logout(request, response)

    @app.get("/api/me")
    def me(user: User):
        return {"username": user["username"]}

    # ---------------- 项目 ----------------
    class ProjectForm:
        def __init__(self, name: Annotated[str, Form()] = "",
                     description: Annotated[str, Form()] = "",
                     role: Annotated[str, Form()] = "", jd: Annotated[str, Form()] = "",
                     note: Annotated[str, Form()] = "",
                     files: Annotated[list[UploadFile] | None, File()] = None):
            texts = {"name": name, "description": description, "role": role, "jd": jd, "note": note}
            # 浏览器提交时会把换行变成 \r\n，统一回来
            self.fields = {k: v.replace("\r\n", "\n").strip() for k, v in texts.items()}
            if any(len(v) > TEXT_MAX for v in self.fields.values()):
                raise HTTPException(413, "文字太长了，请只保留和项目有关的部分。")
            self.files = read_uploads(files or [])

    ProjectInput = Annotated[ProjectForm, Depends()]

    def project_or_404(c, user: dict, project_id: int) -> dict:
        project = db.get_project(c, user["id"], project_id)
        if project is None:
            raise HTTPException(404, "没有找到这个项目，可能已经删掉了。")
        return project

    @app.get("/api/projects")
    def projects(user: User):
        with database.connect() as c:
            return db.list_projects(c, user["id"])

    @app.post("/api/projects", status_code=201)
    def create(user: User, form: ProjectInput):
        check_total(form.fields["description"], [(n, k) for n, k, _ in form.files])
        form.fields["name"] = pick_name(form.fields["name"], form.fields["description"], form.files)
        with database.connect() as c:
            pid = db.create_project(c, user["id"], form.fields)
            for f in form.files:
                db.add_file(c, pid, *f)
            return db.get_project(c, user["id"], pid)

    @app.get("/api/projects/{project_id}")
    def detail(project_id: int, user: User):
        with database.connect() as c:
            return project_or_404(c, user, project_id)

    @app.put("/api/projects/{project_id}")
    def update(project_id: int, user: User, form: ProjectInput,
               remove_files: Annotated[list[int] | None, Form()] = None):
        gone = set(remove_files or [])
        with database.connect() as c:
            old = project_or_404(c, user, project_id)
            kept = [(f["name"], f["kind"]) for f in old["files"] if f["id"] not in gone]
            check_total(form.fields["description"], kept + [(n, k) for n, k, _ in form.files])
            for file_id in gone:
                db.remove_file(c, project_id, file_id)
            for f in form.files:
                db.add_file(c, project_id, *f)
            if not form.fields["name"]:
                form.fields["name"] = pick_name(
                    "", form.fields["description"],
                    [(r["name"], r["kind"], r["data"]) for r in db.file_data(c, project_id)])
            db.update_project(c, project_id, form.fields)
            return db.get_project(c, user["id"], project_id)

    @app.delete("/api/projects/{project_id}", status_code=204)
    def delete(project_id: int, user: User):
        with database.connect() as c:
            if not db.delete_project(c, user["id"], project_id):
                raise HTTPException(404, "没有找到这个项目，可能已经删掉了。")
        jobs.forget(project_id)

    # ---------------- 报告 ----------------
    warmed = threading.Event()

    @app.get("/api/projects/{project_id}/reports")
    def reports(project_id: int, user: User):
        with database.connect() as c:
            project_or_404(c, user, project_id)
            source = db.report_source(c, project_id)
            brief = db.get_brief(c, project_id, source.material_sig)
            state = {"reports": db.list_reports(c, project_id), "confirmed": db.list_confirmed(c, project_id)}
        if not warmed.is_set() and llms is None:
            # 加载模型库要两三秒，趁用户还在看页面先加载好，点生成时就不用等
            warmed.set()
            threading.Thread(target=__import__, args=("openai",), daemon=True).start()
        job = jobs.get(project_id)
        return {**state, "running": jobs.running(project_id) is not None,
                "error": job.error if job else "",
                "errors": {k: p.error for k, p in job.parts.items() if p.error} if job else {},
                "files": brief and {"included": brief["included_files"], "skipped": brief["skipped_files"]}}

    @app.post("/api/projects/{project_id}/reports", status_code=202)
    def generate(project_id: int, body: GenerateBody, user: User):
        kinds = [k for k in REPORT_ORDER if k in body.kinds]
        if not kinds:
            raise HTTPException(400, "没有选要生成的内容。")
        with database.connect() as c:
            project_or_404(c, user, project_id)
        try:
            jobs.start(project_id, kinds)      # 已经在写了就不重复开，页面接着看那一次
        except ValueError:
            raise HTTPException(503, "还没有填模型的 key。在 .env 里填好 OPENAI_API_KEY，再重新启动。")

    @app.post("/api/projects/{project_id}/reports/stop", status_code=204)
    def stop(project_id: int, user: User):
        with database.connect() as c:
            project_or_404(c, user, project_id)
        jobs.stop(project_id)

    @app.get("/api/projects/{project_id}/reports/live")
    def live(project_id: int, user: User):
        """正在写的内容，边写边推（SSE）。每次连上都从头推一遍，所以断线重连不会缺字。"""
        with database.connect() as c:
            project_or_404(c, user, project_id)
        job = jobs.running(project_id)
        if job is None:
            return Response(status_code=204)       # 浏览器收到 204 就不会再重连

        async def push():
            seen: dict = {}
            first, idle = True, 0
            while True:
                news = job.news(seen)
                if news or first:
                    yield f"data: {json.dumps({**news, 'first': first}, ensure_ascii=False)}\n\n"
                    first, idle = False, 0
                if news.get("ended"):
                    return
                idle += 1
                if idle % 150 == 0:                # 太久没消息时发个空行，免得连接被当成断了
                    yield ": \n\n"
                await asyncio.sleep(0.1)

        return StreamingResponse(push(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.put("/api/projects/{project_id}/confirmed", status_code=204)
    def confirm(project_id: int, body: ConfirmBody, user: User):
        with database.connect() as c:
            project_or_404(c, user, project_id)
            db.set_confirmed(c, project_id, body.question.strip(), body.answer.strip())

    @app.get("/api/projects/{project_id}/report.md")
    def download(project_id: int, user: User):
        with database.connect() as c:
            project = project_or_404(c, user, project_id)
            saved = db.list_reports(c, project_id)
            brief = db.get_brief(c, project_id, db.report_source(c, project_id).material_sig) or {}
        if not saved:
            raise HTTPException(404, "还没有生成报告。")
        bundle = ReportBundle(selected=list(saved), contents={k: r["content"] for k, r in saved.items()})
        text = bundle_to_markdown(bundle, {
            "project_name": project["name"], "target": JobTarget(project["role"], project["jd"]).label(),
            "time": max(r["created_at"] for r in saved.values())[:10],
            "n_included": len(brief.get("included_files", [])),
            "n_skipped": len(brief.get("skipped_files", []))})
        name = quote(f"{project['name']}-复习报告.md", safe="")
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    def no_such_api(path: str):
        raise HTTPException(404, "没有这个接口。")

    # ---------------- 页面 ----------------
    @app.get("/{path:path}")
    def page(path: str):
        web = settings.web_dir.resolve()
        file = (web / path).resolve()
        if path and file.is_relative_to(web) and file.is_file():
            # assets 里的文件名带内容指纹，内容变了名字就变，可以放心长期缓存
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        index = web / "index.html"
        if path.startswith("assets/") or not index.is_file():
            return PlainTextResponse("页面还没有打包。在 web 目录运行：npm install，然后 npm run build。", 404)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
