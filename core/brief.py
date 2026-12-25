"""
第二/三层：文件级摘要（map）→ 项目档案（reduce）。

token 控制策略：
  - 只对打分靠前的文件做精读；单文件按块切分，块数有上限
  - 全局 map 预算用完后续文件降级为"仅路径"不再读内容
  - reduce 阶段输入是摘要而非原文
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

from .config import Settings
from .llm import LLM, est_tokens
from .prompts import BRIEF_PROMPT, FILE_SUMMARY_PROMPT
from .scanner import ScanResult, selected_files



def materials_signature(zip_bytes: bytes | None, docs: list[tuple[str, bytes]],
                        pasted: str, user_note: str) -> str:
    """项目材料的指纹。只有它变了才需要重新生成项目档案；
    岗位和 JD 不在其中，所以只改它们时可以复用档案。"""
    h = hashlib.sha256()
    h.update(b"zip:" + (zip_bytes or b""))
    for name, data in sorted(docs):
        h.update(b"\0doc:" + name.encode("utf-8") + b"\0" + data)
    h.update(b"\0pasted:" + pasted.strip().encode("utf-8"))
    h.update(b"\0note:" + user_note.strip().encode("utf-8"))
    return h.hexdigest()


@dataclass
class BriefResult:
    brief: dict
    file_summaries: list[dict] = field(default_factory=list)
    included_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tokens_used: int = 0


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
        "notes": f"仅登记路径：{reason}",
    }


def build_brief(scan: ScanResult, llm: LLM, cfg: Settings,
                user_note: str = "",
                pasted_text: str = "", progress_cb=None,
                map_llm: LLM | None = None) -> BriefResult:
    """map: 逐文件摘要 → reduce: 汇总项目档案。

    map_llm 用于逐文件摘要；不传则与 llm 相同。reduce 始终用 llm。
    """
    map_llm = map_llm or llm
    res = BriefResult(brief={})
    selected = selected_files(scan, cfg.max_files)

    budget = cfg.map_token_budget
    used = 0
    summaries: list[dict] = []

    # 用户粘贴的材料（简历片段/README/项目描述）作为最高优先级的一条"文件"
    if pasted_text.strip():
        for i, ch in enumerate(chunk_text(pasted_text, cfg.chunk_chars * 2, 0), 1):
            if est_tokens(ch) > budget:
                res.notes.append(f"粘贴材料第 {i} 段超出预算，已截断")
                ch = ch[:budget]
            prompt = FILE_SUMMARY_PROMPT.format(tree=scan.tree_text[:2000],
                                                 path=f"用户粘贴材料(第{i}段)", content=ch)
            data = map_llm.chat_json([{"role": "user", "content": prompt}])
            data["path"] = f"用户粘贴材料(第{i}段)"
            summaries.append(data)
            used += est_tokens(ch) + 400
            res.included_files.append(data["path"])
            if progress_cb:
                progress_cb("map", f"已读：{data['path']}")

    for f in selected:
        if used >= budget:
            res.skipped_files.append(f.path)
            summaries.append(_fallback_summary(f.path, f"预算用尽（{f.reason}）"))
            continue
        txt = None
        try:
            with open(os.path.join(scan.root, f.path), "rb") as fh:
                raw = fh.read(300_000)
            for enc in ("utf-8", "gbk", "latin-1"):
                try:
                    txt = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        except OSError:
            continue
        if txt is None:
            res.skipped_files.append(f.path)
            continue
        chunks = chunk_text(txt, cfg.chunk_chars, cfg.chunk_overlap)[: cfg.max_chunks_per_file]
        merged = {"path": f.path, "purpose": "", "key_symbols": [], "tech": [],
                  "exposed": "", "notes": ""}
        for j, ch in enumerate(chunks):
            if used >= budget:
                break
            prompt = FILE_SUMMARY_PROMPT.format(tree=scan.tree_text[:2000],
                                                 path=f"{f.path}（块 {j + 1}/{len(chunks)}）",
                                                 content=ch)
            data = map_llm.chat_json([{"role": "user", "content": prompt}])
            used += est_tokens(prompt) + est_tokens(json.dumps(data, ensure_ascii=False))
            merged["purpose"] = merged["purpose"] or data.get("purpose", "")
            merged["key_symbols"] += data.get("key_symbols", []) [:8]
            merged["tech"] += data.get("tech", [])[:8]
            merged["exposed"] = merged["exposed"] or data.get("exposed", "")
            merged["notes"] = (merged["notes"] + " " + data.get("notes", "")).strip()
            if progress_cb:
                progress_cb("map", f"已读：{f.path}（{j + 1}/{len(chunks)}）")
        merged["key_symbols"] = list(dict.fromkeys(merged["key_symbols"]))[:10]
        merged["tech"] = list(dict.fromkeys(merged["tech"]))[:10]
        merged["reason"] = f.reason
        merged["lines"] = f.lines
        summaries.append(merged)
        res.included_files.append(f.path)

    res.file_summaries = summaries
    res.tokens_used = used

    # ---- reduce ----
    deps_str = "\n".join(f"### {k}\n{v[:1200]}" for k, v in list(scan.dep_hints.items())[:6]) or "（无）"
    sums_str = json.dumps(summaries, ensure_ascii=False)
    # 摘要自身也控长：整体超过 ~12k tokens 就截断 notes
    if est_tokens(sums_str) > 12000:
        for s in summaries:
            s["notes"] = (s.get("notes") or "")[:300]
        sums_str = json.dumps(summaries, ensure_ascii=False)

    prompt = BRIEF_PROMPT.format(
        tree=scan.tree_text[:3000], deps=deps_str, file_summaries=sums_str,
        user_note=(user_note or "（无）")[:2000],
    )
    brief = llm.chat_json([{"role": "user", "content": prompt}])
    if "_raw" in brief:
        res.notes.append("项目档案 JSON 解析失败，原文已保存到 brief['_raw']")
    res.brief = brief
    res.tokens_used = used + est_tokens(prompt) + est_tokens(json.dumps(brief, ensure_ascii=False))
    return res
