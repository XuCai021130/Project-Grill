"""第一层：扫描项目骨架（零 token）。

职责：
  1. 安全解压 zip 到临时目录
  2. 过滤噪声目录/文件（node_modules、venv、二进制、lock 等）
  3. 生成目录树文本 + 文件清单
  4. 识别技术栈线索（依赖文件、Dockerfile、常见配置文件）
  5. 按"信息价值"给文件打分排序，决定后面精读谁
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field

# 解压的上限
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_UNZIP_BYTES = 500 * 1024 * 1024
MAX_UNZIP_FILES = 20_000

NOISE_DIRS = {
    ".git", ".idea", ".vscode", "node_modules", "__pycache__", ".venv", "venv", "env",
    "dist", "build", "target", ".next", ".nuxt", "coverage", ".pytest_cache", ".mypy_cache",
    ".gradle", "vendor", "bin", "obj", ".tox", ".cache", "site-packages", ".eggs",
    "egg-info", ".terraform", "logs", ".DS_Store",
}

TEXT_EXT = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".go", ".rs", ".rb", ".php", ".cs",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".m", ".swift", ".scala", ".lua", ".r", ".pl",
    ".sql", ".html", ".htm", ".css", ".scss", ".less", ".vue", ".svelte",
    ".md", ".markdown", ".txt", ".rst", ".adoc",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".example",     # 不读 .env，里面多半是密码
    ".xml", ".gradle", ".properties", ".proto", ".graphql", ".gql", ".sh", ".bat", ".ps1",
}

NOISE_FILE_PATTERNS = [
    r"package-lock\.json$", r"yarn\.lock$", r"pnpm-lock\.yaml$", r"poetry\.lock$",
    r"requirements.*\.txt$.*lock", r"composer\.lock$", r"Cargo\.lock$", r"go\.sum$",
    r"\.min\.(js|css)$", r"\.map$", r"\.(png|jpg|jpeg|gif|svg|ico|webp|bmp)$",
    r"\.(pdf|docx?|xlsx?|pptx?|zip|tar|gz|rar)$", r"\.(pyc|pyo|class|jar|dll|so|dylib|exe)$",
    r"\.(woff2?|ttf|eot|otf|mp3|mp4|wav|avi|mov)$", r"\.(db|sqlite|sqlite3|log)$",
]

DEP_FILES = ["requirements.txt", "package.json", "pom.xml", "build.gradle", "build.gradle.kts",
             "go.mod", "Cargo.toml", "pyproject.toml", "setup.py", "composer.json",
             "Gemfile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
             "Makefile", "README.md", "readme.md"]

ENTRY_HINTS = re.compile(
    r"(^|/)(main|app|server|index|manage|wsgi|asgi|application|bootstrap|start|entry|__init__)\.[\w]+$"
    r"|(^|/)(routes?|controllers?|handlers?|views?|api|endpoints?|services?|dao|repository|models?|schemas?)(/|\.)",
    re.I,
)


@dataclass
class FileInfo:
    path: str          # 相对项目根
    size: int
    lines: int
    ext: str
    score: float = 0.0
    reason: str = ""
    skipped: bool = False
    skip_reason: str = ""


@dataclass
class ScanResult:
    root: str
    files: list[FileInfo] = field(default_factory=list)
    tree_text: str = ""
    dep_hints: dict[str, str] = field(default_factory=dict)  # 依赖文件名 -> 截断内容
    total_files: int = 0
    total_bytes: int = 0


def _entry_name(info: zipfile.ZipInfo) -> str:
    """压缩包里的路径。Windows 自带的压缩功能用 GBK 存中文名，又不做标记，Python 会读成乱码。"""
    name = info.filename
    if not info.flag_bits & 0x800:       # 没有标明是 UTF-8
        try:
            name = name.encode("cp437").decode("gbk")
        except UnicodeError:
            pass
    return name.replace("\\", "/")


def safe_extract_zip(zip_path: str, dest: str) -> str:
    """解压到 dest。压缩包是别人给的，不能信：

    - 路径里有 ..、盘符或开头是 / 的不要，否则能把文件写到别的地方去
    - 总大小和文件数有上限，防止很小的压缩包解出几十 GB
    - 依赖、构建产物这些本来就不读的目录，直接不解压
    """
    os.makedirs(dest, exist_ok=True)
    total = count = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            parts = [p for p in _entry_name(info).split("/") if p not in ("", ".")]
            if info.is_dir() or not parts or _entry_name(info).startswith("/"):
                continue
            if any(p == ".." or ":" in p for p in parts) or any(p in NOISE_DIRS for p in parts[:-1]):
                continue
            if info.file_size > MAX_FILE_BYTES:
                continue
            total, count = total + info.file_size, count + 1
            if total > MAX_UNZIP_BYTES or count > MAX_UNZIP_FILES:
                raise ValueError("压缩包解开后太大了。删掉依赖、数据和构建产物，只留源码再打包。")
            target = os.path.join(dest, *parts)
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            except OSError:        # 系统不允许的文件名，或者和别的条目冲突，跳过这一个
                continue
    return dest


def _is_noise_file(name: str) -> bool:
    for p in NOISE_FILE_PATTERNS:
        if re.search(p, name, re.I):
            return True
    return False


def _read_text(path: str, limit: int = 200_000) -> str | None:
    try:
        with open(path, "rb") as f:
            raw = f.read(limit)
        if b"\x00" in raw[:1024]:
            return None
        for enc in ("utf-8", "gbk", "latin-1"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
    except OSError:
        return None
    return None


def build_tree(root: str, max_lines: int = 120, max_depth: int = 4) -> str:
    lines: list[str] = []

    def walk(d: str, prefix: str, depth: int):
        if len(lines) >= max_lines or depth > max_depth:
            return
        try:
            entries = sorted(os.listdir(d), key=lambda x: (not os.path.isdir(os.path.join(d, x)), x.lower()))
        except OSError:
            return
        entries = [e for e in entries if e not in NOISE_DIRS and not e.startswith(".")]
        for i, e in enumerate(entries):
            if len(lines) >= max_lines:
                return
            p = os.path.join(d, e)
            last = i == len(entries) - 1
            branch = "└── " if last else "├── "
            if os.path.isdir(p):
                lines.append(prefix + branch + e + "/")
                walk(p, prefix + ("    " if last else "│   "), depth + 1)
            else:
                lines.append(prefix + branch + e)

    lines.append(os.path.basename(root) + "/")
    walk(root, "", 0)
    if len(lines) >= max_lines:
        lines.append("... (目录树已截断)")
    return "\n".join(lines)


def scan_project(root: str, max_files: int = 30, tree_max_lines: int = 120) -> ScanResult:
    res = ScanResult(root=root)
    all_files: list[FileInfo] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in NOISE_DIRS and not d.startswith(".")]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            res.total_files += 1
            res.total_bytes += size
            ext = os.path.splitext(fn)[1].lower()
            txt = _read_text(full) if ext in TEXT_EXT and not _is_noise_file(rel) else None
            if txt is None:
                all_files.append(FileInfo(rel, size, 0, ext, skipped=True,
                                          skip_reason="非文本或噪声文件"))
                continue
            lines = txt.count("\n") + 1
            all_files.append(FileInfo(rel, size, lines, ext))

    # 依赖/配置线索
    for f in all_files:
        base = os.path.basename(f.path)
        if base in DEP_FILES or base.lower() in {d.lower() for d in DEP_FILES}:
            txt = _read_text(os.path.join(root, f.path), 20_000) or ""
            res.dep_hints[f.path] = txt[:4000]

    # 打分：README/依赖 > 入口/路由 > 核心模块 > 其他
    for f in all_files:
        if f.skipped:
            continue
        s, reason = 0.0, ""
        low = f.path.lower()
        base = os.path.basename(low)
        if base.startswith("readme") or base in {d.lower() for d in DEP_FILES}:
            s, reason = 100, "文档/依赖配置"
        elif ENTRY_HINTS.search(low):
            s, reason = 70, "入口/路由/核心层"
        elif f.ext in {".md", ".markdown"}:
            s, reason = 60, "文档"
        elif f.ext in {".py", ".java", ".go", ".ts", ".js", ".tsx", ".jsx", ".kt", ".rs"}:
            s, reason = 40, "业务代码"
        elif f.ext in {".yaml", ".yml", ".toml", ".json", ".xml", ".sql", ".proto"}:
            s, reason = 30, "配置/数据定义"
        else:
            s, reason = 10, "其他文本"
        if len(low.split("/")) <= 2:
            s += 8
        s += min(f.lines / 200.0, 8)
        if f.lines < 5:
            s -= 15
        f.score, f.reason = s, reason

    candidates = sorted([f for f in all_files if not f.skipped], key=lambda x: -x.score)
    for f in candidates[max_files:]:
        f.skipped = True
        f.skip_reason = "超出精读名额（优先级较低）"

    res.files = all_files
    res.tree_text = build_tree(root, tree_max_lines)
    return res


def selected_files(res: ScanResult, limit: int) -> list[FileInfo]:
    return sorted([f for f in res.files if not f.skipped], key=lambda x: -x.score)[:limit]
