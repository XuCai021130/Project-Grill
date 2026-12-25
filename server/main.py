"""FastAPI 应用：/api 下是接口，其余路径交给打包好的前端页面。

这个文件不能加 from __future__ import annotations：
它把类型注解变成字符串，FastAPI 就认不出 create_app 里定义的登录依赖，
会把它当成一个普通的网址参数，登录检查不再执行。
"""
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

from . import db
from .auth import Auth
from .materials import MB, TEXT_MAX, check_total, pick_name, read_uploads
from .settings import ServerSettings, load_settings

BODY_MAX = 100 * MB
# 页面里会显示模型写的内容，只允许加载自己的脚本，就算混进恶意代码也跑不起来
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


class LoginBody(BaseModel):
    username: str
    password: str


def create_app(settings: ServerSettings | None = None) -> FastAPI:
    settings = settings or load_settings()
    database = db.Database(settings.db_path)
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
