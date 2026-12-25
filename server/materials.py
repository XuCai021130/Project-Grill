"""检查用户交上来的材料：只收能用的文件，并给项目起个名字。"""
from __future__ import annotations

import io
import zipfile
from pathlib import PurePosixPath

from fastapi import HTTPException, UploadFile

from core.brief import UNNAMED, decode_text, guess_project_name

DOC_EXT = {".md", ".markdown", ".txt"}
MB = 1024 * 1024
ZIP_MAX, DOC_MAX = 50 * MB, 2 * MB
MAX_DOCS = 20
TEXT_MAX = 200_000

File = tuple[str, str, bytes]     # 文件名、类型（zip / doc）、内容


def read_uploads(files: list[UploadFile]) -> list[File]:
    out: list[File] = []
    for f in files:
        name = PurePosixPath((f.filename or "").replace("\\", "/")).name
        if not name:
            continue
        ext = PurePosixPath(name).suffix.lower()
        if ext == ".zip":
            data = f.file.read(ZIP_MAX + 1)
            if len(data) > ZIP_MAX:
                raise HTTPException(413, f"「{name}」超过 50 MB。删掉依赖和构建产物，只留源码再打包。")
            if not zipfile.is_zipfile(io.BytesIO(data)):
                raise HTTPException(400, f"「{name}」打不开，不是有效的 zip 文件。")
            out.append((name, "zip", data))
        elif ext in DOC_EXT:
            data = f.file.read(DOC_MAX + 1)
            if len(data) > DOC_MAX:
                raise HTTPException(413, f"「{name}」超过 2 MB。文档只要和项目有关的部分就够了。")
            out.append((name, "doc", data))
        else:
            raise HTTPException(400, f"「{name}」暂时读不了，只支持 .zip、.md 和 .txt。")
    return out


def check_total(description: str, files: list[tuple[str, str]]) -> None:
    """files 是保存之后会有的全部文件（文件名、类型）。"""
    kinds = [kind for _, kind in files]
    if not description.strip() and not files:
        raise HTTPException(400, "至少写一段项目介绍，或者上传一个文件。")
    if kinds.count("zip") > 1:
        raise HTTPException(400, "一个项目只能放一个代码压缩包，请先移除原来的。")
    if kinds.count("doc") > MAX_DOCS:
        raise HTTPException(400, f"文档最多 {MAX_DOCS} 个。")
    names = [name for name, _ in files]
    if dup := next((n for n in names if names.count(n) > 1), None):
        raise HTTPException(400, f"有两个文件都叫「{dup}」，请移除一个。")


def _readme_in_zip(data: bytes) -> str:
    """压缩包里最外层的 README，用来猜项目名。"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        found = [i for i in z.infolist()
                 if PurePosixPath(i.filename).name.lower() in {"readme.md", "readme.txt"}]
        if not found:
            return ""
        with z.open(min(found, key=lambda i: i.filename.count("/"))) as f:
            return decode_text(f.read(8000))


def pick_name(given: str, description: str, files: list[File]) -> str:
    """没填名字就从材料里猜：介绍 → 文档 → 压缩包里的 README → 文件名。"""
    if given.strip():
        return given.strip()[:60]
    texts = [description, *(decode_text(d[:8000]) for _, kind, d in files if kind == "doc")]
    for _, kind, data in files:
        if kind == "zip":
            try:
                texts.append(_readme_in_zip(data))
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
                pass        # 加密或格式少见的压缩包，名字猜不到就算了
    for t in texts:
        if (name := guess_project_name(t)) != UNNAMED:
            return name
    return PurePosixPath(files[0][0]).stem[:60] if files else UNNAMED
