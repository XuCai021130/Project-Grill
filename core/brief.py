"""把用户给的东西整理成「项目材料」，供报告和模拟面试共用。

两条路：
  - 原文直用（direct_brief）：只有文字、没有代码时，一个字不改直接用，不调用模型。
    压缩会丢指标和细节，还要多等，几千字的描述没有压缩的必要。
  - 读代码（build_brief）：有代码库时，给重要的文件逐个做摘要，和目录、依赖放在一起。
    用户自己写的描述仍然原样保留。

以前摘要之后还有一步「汇总成项目档案」，现在去掉了：它要多等二十多秒，会再丢一次细节，
而且实测 qwen4-max 经常不按格式汇总，自己出起面试题来。现在的模型一次读得下全部摘要。

token 控制：
  - 只精读打分靠前的文件；单文件按块切分，块数有上限
  - 调用模型之前先按预算排好要读哪些块，排不进的文件只登记路径
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from .config import Settings
from .llm import LLM, est_tokens
from .prompts import FILE_SUMMARY_PROMPT
from .scanner import ScanResult, safe_extract_zip, scan_project, selected_files

SUMMARY_OUT_TOKENS = 400   # 每块摘要的输出，按这个数预估
PASTED_NAME = "粘贴的项目描述"
UNNAMED = "未命名项目"
SUMMARY_FIELDS = ("purpose", "facts")                              # 少了这些就算没读成
SUMMARIES_MAX_TOKENS = 12000    # 所有摘要加起来的上限，超了就先截短 notes


def materials_signature(zip_bytes: bytes | None, docs: list[tuple[str, bytes]],
                        pasted: str, user_note: str) -> str:
    """项目材料的指纹。只有它变了才需要重新整理项目材料；
    岗位和 JD 不在其中，所以只改它们时可以复用。"""
    h = hashlib.sha256()
    h.update(b"zip:" + (zip_bytes or b""))
    for name, data in sorted(docs):
        h.update(b"\0doc:" + name.encode("utf-8") + b"\0" + data)
    h.update(b"\0pasted:" + pasted.strip().encode("utf-8"))
    h.update(b"\0note:" + user_note.strip().encode("utf-8"))
    return h.hexdigest()


@dataclass
class BriefResult:
    source_text: str = ""       # 用户自己写的描述，一字不改
    code_text: str = ""         # 从代码库整理出的目录、依赖和文件摘要；没有代码时为空
    project_name: str = UNNAMED
    user_note: str = ""
    confirmed: list[tuple[str, str]] = field(default_factory=list)   # 后来补上的：（问题，回答）
    file_summaries: list[dict] = field(default_factory=list)
    included_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tokens_used: int = 0

    @property
    def has_code(self) -> bool:
        return bool(self.code_text)

    @property
    def ready(self) -> bool:
        """材料是否可用：有原文，或者至少读成了一个文件。"""
        return bool(self.source_text or self.code_text)

    def material_text(self) -> str:
        """放进报告和面试 prompt 的【项目材料】。"""
        parts = []
        if self.source_text:
            parts.append("【候选人自己写的项目描述】（原文，数字和说法以这里为准）\n" + self.source_text)
        if self.code_text:
            parts.append("【从代码库读到的内容】（只读了一部分重要文件；描述里写了、这里没看到的，"
                         "可能只是没读到，不要断言没实现）\n" + self.code_text)
        if self.user_note:
            parts.append("【候选人的补充说明】\n" + self.user_note)
        if self.confirmed:
            parts.append("【候选人后来确认的信息】（和描述一样可信，用到相关的地方就按这里的讲，"
                         "这些问题不要再标【待你确认】；回答是没做过的，就按没做过来讲）\n"
                         + "\n".join(f"- 问：{q}　答：{a}" for q, a in self.confirmed))
        return "\n\n".join(parts)


def guess_project_name(text: str) -> str:
    """从描述的开头猜项目名，不为此多调一次模型。猜不准就用「未命名项目」。"""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for ln in lines[:8]:
        m = re.match(r"^[#>*\-\s]*项目(?:名称|名)\s*[*]*\s*[:：]\s*[*]*\s*(.+)$", ln)
        if m:
            return m.group(1).strip(" *#")[:40]
    if lines:
        first = re.sub(r"^(这是)?(我的)?项目(描述|介绍|经历|简介)?\s*[:：]?\s*", "", lines[0].lstrip("#>*- "))
        first = first.strip(" *#")
        if 0 < len(first) <= 30 and not re.search(r"[。，；！？]", first):
            return first
    return UNNAMED


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def direct_brief(docs: list[tuple[str, bytes]], pasted: str, user_note: str,
                 cfg: Settings) -> BriefResult | None:
    """没有代码、文字又不长时，原文直接当材料用。太长或没有内容则返回 None，改走压缩。"""
    parts, names = [], []
    if pasted.strip():
        parts.append(pasted.strip())
        names.append(PASTED_NAME)
    for name, data in docs:
        text = decode_text(data).strip()
        if text:
            parts.append(f"（以下来自文档 {name}）\n{text}" if parts or len(docs) > 1 else text)
            names.append(name)
    text = "\n\n".join(parts)
    if not text or len(text) > cfg.direct_text_chars:
        return None
    return BriefResult(source_text=text, project_name=guess_project_name(text),
                       user_note=user_note.strip(), included_files=names)


def chunk_text(text: str, chunk_chars: int, overlap: int) -> list[str]:
    if len(text) <= chunk_chars:
        return [text]
    chunks, i = [], 0
    while i < len(text):
        chunks.append(text[i:i + chunk_chars])
        if i + chunk_chars >= len(text):
            break
        i += chunk_chars - overlap
    return chunks


def _fallback_summary(rel: str, reason: str) -> dict:
    return {
        "path": rel,
        "purpose": "（未精读）",
        "key_symbols": [],
        "tech": [],
        "exposed": "",
        "facts": [],
        "notes": f"仅登记路径：{reason}",
    }


def _read_source(path: str) -> str | None:
    try:
        with open(path, "rb") as fh:
            return decode_text(fh.read(300_000))
    except OSError:
        return None


def _as_list(v) -> list[str]:
    """模型偶尔会把数组写成字符串，统一成列表。"""
    if isinstance(v, list):
        return [str(x) for x in v if x]
    return [str(v)] if v else []


def _merge_summaries(path: str, parts: list[dict]) -> dict:
    """把同一个文件各块的摘要合成一条。"""
    def uniq(key: str, limit: int) -> list[str]:
        return list(dict.fromkeys(x for p in parts for x in _as_list(p.get(key))))[:limit]

    return {
        "path": path,
        "purpose": next((p["purpose"] for p in parts if p.get("purpose")), ""),
        "key_symbols": uniq("key_symbols", 10),
        "tech": uniq("tech", 10),
        "exposed": next((p["exposed"] for p in parts if p.get("exposed")), ""),
        "facts": uniq("facts", 20),
        "notes": " ".join(str(p["notes"]) for p in parts if p.get("notes")),
    }


def build_brief(scan: ScanResult, map_llm: LLM, cfg: Settings,
                user_note: str = "", pasted_text: str = "",
                progress_cb=None) -> BriefResult:
    """给重要的文件逐个做摘要（并行），和目录、依赖、用户原文放在一起。

    progress_cb(msg, done, total) 只在调用方所在的线程里触发。
    """
    pasted_text = pasted_text.strip()
    res = BriefResult(user_note=user_note.strip())

    # ---- 1. 列出要读的材料：(名字, 分块, 附加信息) ----
    sources: list[tuple[str, list[str], dict]] = []
    if pasted_text and len(pasted_text) <= cfg.direct_text_chars:
        res.source_text = pasted_text          # 原样保留，不做摘要
        res.included_files.append(PASTED_NAME)
    elif pasted_text:
        sources.append((PASTED_NAME, chunk_text(pasted_text, cfg.chunk_chars * 2, 0), {}))
    for f in selected_files(scan, cfg.max_files):
        txt = _read_source(os.path.join(scan.root, f.path))
        if txt is None:
            res.skipped_files.append(f.path)
            continue
        chunks = chunk_text(txt, cfg.chunk_chars, cfg.chunk_overlap)[: cfg.max_chunks_per_file]
        sources.append((f.path, chunks, {"reason": f.reason, "lines": f.lines}))

    # ---- 2. 先按预算排好读哪些块，再统一发出去 ----
    planned = 0
    jobs: list[tuple[int, int, str, int]] = []   # (第几份材料, 第几块, prompt, 预估 token)
    for si, (name, chunks, _) in enumerate(sources):
        for ci, ch in enumerate(chunks):
            if planned >= cfg.map_token_budget:
                break
            prompt = FILE_SUMMARY_PROMPT.format(
                tree=scan.tree_text[:2000],
                path=f"{name}（块 {ci + 1}/{len(chunks)}）", content=ch)
            cost = est_tokens(prompt) + SUMMARY_OUT_TOKENS
            jobs.append((si, ci, prompt, cost))
            planned += cost

    # ---- 3. 并行读 ----
    results: dict[int, dict[int, dict]] = {}
    failures: list[tuple[int, Exception]] = []
    if jobs:
        with ThreadPoolExecutor(max_workers=max(1, cfg.map_concurrency)) as pool:
            futures = {
                pool.submit(map_llm.chat_json, [{"role": "user", "content": prompt}],
                            label=f"读文件：{sources[si][0]}", required=SUMMARY_FIELDS): (si, ci)
                for si, ci, prompt, _ in jobs
            }
            for done, fut in enumerate(as_completed(futures), 1):
                si, ci = futures[fut]
                try:
                    data = fut.result()
                    if "_raw" in data:
                        raise ValueError(f"模型没有按格式返回 {sources[si][0]} 的摘要")
                    results.setdefault(si, {})[ci] = data
                except Exception as e:     # 个别文件失败不影响其它文件
                    failures.append((si, e))
                if progress_cb:
                    try:
                        progress_cb(f"已读 {done}/{len(jobs)}：{sources[si][0]}", done, len(jobs))
                    except BaseException:      # 调用方不想继续了：还没开始读的就别读了
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise
        if len(failures) == len(jobs):     # 全部失败多半是 key 或网络问题，直接报出来
            raise failures[0][1]

    failed_names = {sources[si][0] for si, _ in failures}
    summaries: list[dict] = []
    for si, (name, _, extra) in enumerate(sources):
        parts = [results[si][ci] for ci in sorted(results.get(si, {}))]
        if parts:
            summaries.append({**_merge_summaries(name, parts), **extra})
            res.included_files.append(name)
        else:
            reason = "读取失败" if name in failed_names else "预算用尽"
            summaries.append(_fallback_summary(name, reason))
            res.skipped_files.append(name)
    for name in sorted(failed_names):
        res.notes.append(f"{name} 有部分内容读取失败，报告可能没覆盖到")

    # ---- 4. 拼成材料 ----
    if est_tokens(json.dumps(summaries, ensure_ascii=False)) > SUMMARIES_MAX_TOKENS:
        for s in summaries:     # 只截短 notes，facts 不动，那里是指标
            s["notes"] = (s.get("notes") or "")[:300]
    res.file_summaries = summaries
    if results:
        deps = "\n".join(f"### {k}\n{v[:1200]}" for k, v in list(scan.dep_hints.items())[:6])
        res.code_text = "\n\n".join([
            "目录结构：\n" + scan.tree_text[:3000],
            "依赖与配置文件：\n" + (deps or "（无）"),
            "各文件摘要：\n" + "\n".join(json.dumps(s, ensure_ascii=False) for s in summaries),
        ])
    res.project_name = guess_project_name(pasted_text)
    if res.project_name == UNNAMED:
        readme = next((v for k, v in sorted(scan.dep_hints.items(), key=lambda kv: kv[0].count("/"))
                       if os.path.basename(k).lower() == "readme.md"), "")
        res.project_name = guess_project_name(readme)
    res.tokens_used = planned
    return res


def read_materials(zip_bytes: bytes | None, docs: list[tuple[str, bytes]], pasted: str,
                   user_note: str, map_llm: LLM, cfg: Settings, progress_cb=None) -> BriefResult:
    """整理项目材料的入口：能原文直用就直用，否则解压、扫描、逐个文件做摘要。"""
    if not zip_bytes:
        direct = direct_brief(docs, pasted, user_note, cfg)
        if direct is not None:
            return direct
    with tempfile.TemporaryDirectory(prefix="grill_", ignore_cleanup_errors=True) as tmp:
        root = os.path.join(tmp, "项目")
        os.makedirs(root)
        if zip_bytes:
            zip_path = os.path.join(tmp, "upload.zip")
            with open(zip_path, "wb") as f:
                f.write(zip_bytes)
            try:
                safe_extract_zip(zip_path, root)
            except (RuntimeError, NotImplementedError, zipfile.BadZipFile) as e:
                raise ValueError("压缩包打不开，可能加了密码，或者文件坏了。重新打包一个再试。") from e
        if docs:
            # 单独放一个文件夹：和压缩包里的 README.md 重名时不会互相覆盖
            folder = os.path.join(root, "上传的文档")
            os.makedirs(folder, exist_ok=True)
            for name, data in docs:
                with open(os.path.join(folder, os.path.basename(name)), "wb") as f:
                    f.write(data)
        scan = scan_project(root, max_files=cfg.max_files, tree_max_lines=cfg.tree_max_lines)
        return build_brief(scan, map_llm, cfg, user_note=user_note, pasted_text=pasted,
                           progress_cb=progress_cb)
