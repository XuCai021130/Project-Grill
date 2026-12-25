"""商汤小浣熊 · 自由创新赛 demo —— 项目拷打助手（第一版）

运行： streamlit run app.py
流程： 上传 1~N 份材料 → 填目标岗位 / 粘贴 JD（选填）→ 勾选要的报告 → 生成 → 面试前复习
      只有文字时原文直用，不压缩；有代码时才逐个文件做摘要
      材料没变、只改了岗位或 JD 时，复用整理好的材料，只重新生成报告
独立入口：⚔️ 模拟面试拷打
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import tempfile
import time

import streamlit as st

from core.brief import (UNNAMED, BriefResult, build_brief, direct_brief,
                        materials_signature)
from core.cards import cards_to_markdown
from core.config import default_settings, thinking_for
from core.interviewer import InterviewSession
from core.llm import LLM, CallRecord
from core.reports import (REPORT_ORDER, REPORT_TYPES, ReportBundle, bundle_to_markdown,
                          stream_reports)
from core.scanner import ScanResult, safe_extract_zip, scan_project
from core.target import JD_MAX_CHARS, JobTarget

st.set_page_config(page_title="项目拷打助手", page_icon="🥊", layout="wide")

# ---------------- session state ----------------
for k, v in {"scan": None, "briefres": None, "bundle": None, "session": None,
             "meta": {}, "uploaded_sig": None, "target": None, "timing": None}.items():
    if k not in st.session_state:
        st.session_state[k] = v


def get_llm() -> LLM | None:
    cfg = default_settings()
    if not cfg.api_key:
        st.error("未检测到 OPENAI_API_KEY。请在 .env 中配置（见 .env.example），然后重启。")
        return None
    return LLM(cfg.api_key, cfg.base_url, cfg.model,
               enable_thinking=thinking_for(cfg.model, cfg.enable_thinking))


def get_map_llm(main: LLM) -> LLM:
    """逐文件摘要用的模型；MAP_MODEL 与主模型相同时直接复用。"""
    cfg = default_settings()
    if cfg.map_model == cfg.model:
        return main
    return LLM(cfg.api_key, cfg.base_url, cfg.map_model,
               enable_thinking=thinking_for(cfg.map_model, cfg.enable_thinking))


def hide_partial_diagram(md: str) -> str:
    """流程图只有写完才画得出来，没写完时先放占位。"""
    i = md.rfind("```mermaid")
    if i != -1 and "```" not in md[i + 3:]:
        return md[:i] + "*正在画架构图……*"
    return md


def show_timing(records: list[CallRecord], total: float) -> None:
    st.markdown("**本次耗时**")
    st.caption(f"总共 {total:.0f} 秒，调用模型 {len(records)} 次")
    with st.expander("每一步花了多久"):
        st.dataframe([{
            "步骤": r.label, "秒": round(r.seconds, 1),
            "首字(秒)": None if r.first_token_s is None else round(r.first_token_s, 1),
            "输出 token": r.completion_tokens, "其中思考": r.reasoning_tokens, "模型": r.model,
        } for r in records], hide_index=True)


# ---------------- 侧边栏 ----------------
with st.sidebar:
    st.markdown("### 🥊 项目拷打助手")
    st.caption("面试前 5 分钟，把项目捡回来。")
    cfg = default_settings()
    st.markdown("---")
    st.markdown("**模型**")
    st.caption(f"主模型（报告/面试）：{cfg.model}")
    st.caption(f"摘要模型（逐文件阅读）：{cfg.map_model}")
    st.caption(f"`{cfg.base_url or 'openai official'}`")
    st.markdown("**控制**")
    if st.button("🔄 清空当前结果", use_container_width=True):
        for k in ["scan", "briefres", "bundle", "session", "meta", "uploaded_sig", "target",
                  "timing"]:
            st.session_state[k] = None if k != "meta" else {}
        st.rerun()

    if st.session_state.briefres:
        br: BriefResult = st.session_state.briefres
        st.markdown("---")
        st.markdown("**本次处理**")
        st.caption(f"精读文件 {len(br.included_files)} 个 / 跳过 {len(br.skipped_files)} 个")
        if br.tokens_used:
            st.caption(f"读代码估算消耗 ≈ {br.tokens_used} tokens")
        with st.expander("查看纳入/跳过清单"):
            st.write("**纳入**")
            st.write("\n".join(f"- {p}" for p in br.included_files) or "—")
            st.write("**跳过**")
            st.write("\n".join(f"- {p}" for p in br.skipped_files) or "—")
            for n in br.notes:
                st.warning(n)
        if st.session_state.timing:
            show_timing(*st.session_state.timing)

tab_report, tab_grill = st.tabs(["📄 生成复习报告", "⚔️ 模拟面试拷打"])

# ==================== Tab 1 ====================
with tab_report:
    st.markdown("#### 1 · 上传材料")
    up_zip = st.file_uploader("上传项目 zip（推荐，含 README 与代码）", type=["zip"])
    cols = st.columns(2)
    with cols[0]:
        up_docs = st.file_uploader("或上传文档：README / 简历 / 项目说明（可多选）",
                                   type=["md", "txt", "markdown"], accept_multiple_files=True)
    with cols[1]:
        pasted = st.text_area("或直接粘贴：项目描述 / 简历里的项目段落 / README 片段",
                              height=120, placeholder="粘贴你的项目经历描述或 README 内容……")

    st.markdown("#### 2 · 求职目标（都选填，决定出题和追问的侧重）")
    role_input = st.text_input("目标岗位", placeholder="如：Java 后端实习 / 大模型应用开发 / 前端（React）")
    jd_input = st.text_area("岗位 JD（粘贴招聘原文，有 JD 时岗位可以不填）", height=150,
                            placeholder="粘贴岗位职责、任职要求、加分项……\n"
                                        "有了 JD，八股清单会多出「JD 核心要求、项目未涉及」一节，模拟面试也会穿插相关问题。")
    if len(jd_input.strip()) > JD_MAX_CHARS:
        st.caption(f"⚠️ JD 超过 {JD_MAX_CHARS} 字，只会使用前 {JD_MAX_CHARS} 字。")
    if not role_input.strip() and not jd_input.strip():
        st.caption("未填岗位和 JD：按项目本身的技术栈出题，不偏向特定岗位。")

    st.markdown("#### 3 · 要生成哪些内容（可多选）")
    c = st.columns(3)
    want = {}
    for i, (k, label) in enumerate(REPORT_TYPES.items()):
        want[k] = c[i].checkbox(label, value=True, key=f"want_{k}")

    user_note = st.text_input("补充说明（可选）：比如'重点讲讲订单模块' / '我是校招'")

    if st.button("🚀 生成复习报告", type="primary", use_container_width=True):
        llm = get_llm()
        sel_types = [k for k, v in want.items() if v]
        if not llm:
            st.stop()
        if not sel_types:
            st.warning("至少勾选一项报告内容。")
            st.stop()
        if not up_zip and not up_docs and not pasted.strip():
            st.warning("请至少提供一份材料（zip / 文档 / 粘贴文本）。")
            st.stop()

        cfg = default_settings()
        target = JobTarget(role_input, jd_input)
        t0 = time.perf_counter()
        docs = [(d.name, d.getvalue()) for d in (up_docs or [])]
        sig = materials_signature(up_zip.getvalue() if up_zip else None, docs, pasted, user_note)
        prev: BriefResult | None = st.session_state.briefres
        reuse = sig == st.session_state.uploaded_sig and prev is not None and prev.ready
        map_llm = get_map_llm(llm)

        if reuse:
            br = prev
        else:
            br = None if up_zip else direct_brief(docs, pasted, user_note, cfg)
            if br is None:      # 有代码，或文字太长：扫描并逐个文件做摘要
                bar = st.progress(0.0, text="扫描项目……")

                def cb(msg, done, total):
                    bar.progress(done / total, text=msg)

                tmp = tempfile.mkdtemp(prefix="grill_")
                root = os.path.join(tmp, "proj")
                os.makedirs(root, exist_ok=True)
                if up_zip:
                    zp = os.path.join(tmp, "upload.zip")
                    with open(zp, "wb") as f:
                        f.write(up_zip.getbuffer())
                    safe_extract_zip(zp, root)
                # 文档类材料并入扫描目录，便于统一处理
                for name, data in docs:
                    with open(os.path.join(root, os.path.basename(name)), "wb") as f:
                        f.write(data)
                scan = scan_project(root, max_files=cfg.max_files, tree_max_lines=cfg.tree_max_lines)
                st.session_state.scan = scan
                br = build_brief(scan, map_llm, cfg, user_note=user_note, pasted_text=pasted,
                                 progress_cb=cb)
                bar.empty()
                if not br.ready:
                    st.error("没有读到可用的内容，这次先不生成报告。请检查上传的文件里有没有代码或文档。")
                    st.stop()
            st.session_state.briefres = br
            st.session_state.uploaded_sig = sig
        st.session_state.target = target

        # 几份报告同时写，各占一个标签页，谁有新内容就更新谁
        bundle = ReportBundle(selected=[t for t in REPORT_ORDER if t in sel_types])
        status = st.empty()
        boxes = {t: tab.empty() for t, tab in
                 zip(bundle.selected, st.tabs([REPORT_TYPES[t] for t in bundle.selected]))}
        live = {t: "" for t in bundle.selected}
        painted = dict.fromkeys(bundle.selected, 0.0)

        def show_status():
            status.caption("　".join(
                f"{'✓' if t in bundle.contents else '✗' if t in bundle.errors else '…'} {REPORT_TYPES[t]}"
                for t in bundle.selected))

        show_status()
        for ev in stream_reports(br, target, sel_types, llm):
            t = ev.report
            if ev.kind == "delta":
                live[t] += ev.text
                now = time.perf_counter()
                if now - painted[t] > 0.25:     # 每份每秒最多刷新 4 次，太频繁页面会卡
                    boxes[t].markdown(hide_partial_diagram(live[t]))
                    painted[t] = now
                continue
            bundle.apply(ev)
            if ev.kind == "card":
                boxes[t].markdown(cards_to_markdown(bundle.cards))
                continue
            show_status()
            if ev.kind == "done":
                boxes[t].markdown(ev.text)
            else:
                boxes[t].error(ev.text)

        name = br.project_name
        if name == UNNAMED:     # 描述里没猜出名字，就用架构梳理的标题
            m = re.search(r"^#\s*项目架构梳理[:：]\s*(.+)$", bundle.contents.get("arch", ""), re.M)
            name = m.group(1).strip() if m else name
        st.session_state.bundle = bundle
        st.session_state.meta = {
            "project_name": name,
            "target": target.label(),
            "time": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "n_included": len(br.included_files),
            "n_skipped": len(br.skipped_files),
            "reused": reuse and br.has_code,
        }
        records = llm.records + (map_llm.records if map_llm is not llm else [])
        st.session_state.timing = (records, time.perf_counter() - t0)
        st.session_state.session = None
        st.rerun()

    # ---- 展示结果 ----
    br: BriefResult | None = st.session_state.briefres
    bundle = st.session_state.bundle

    if br and br.has_code and br.ready:
        with st.expander("🧩 从代码里读到了什么（报告和面试的依据之一，可审阅）", expanded=False):
            st.json(br.file_summaries)

    if bundle:
        st.markdown("---")
        meta = st.session_state.meta or {}
        st.markdown(f"### 结果 · {meta.get('project_name', '')}")
        st.caption(f"求职目标：{meta.get('target', '')} ｜ {meta.get('time', '')} ｜ "
                   f"纳入 {meta.get('n_included', 0)} / 跳过 {meta.get('n_skipped', 0)}")
        if meta.get("reused"):
            st.info("项目材料没变，这次没有重新读代码，只按新的岗位 / JD 重新生成了报告。")

        for t, tab in zip(bundle.selected, st.tabs([REPORT_TYPES[t] for t in bundle.selected])):
            if t in bundle.errors:
                tab.error(f"这份没有生成成功，再点一次「生成」可以重试。原因：{bundle.errors[t]}")
            else:
                tab.markdown(bundle.contents.get(t, ""))

        md = bundle_to_markdown(bundle, meta)
        fname = f"项目拷打报告_{meta.get('project_name', 'project')}.md"
        st.download_button("⬇️ 下载全部结果（.md）", data=md.encode("utf-8"),
                           file_name=fname, mime="text/markdown",
                           use_container_width=True)
        with st.expander("查看合并后的 .md 原文"):
            st.code(md, language="markdown")

# ==================== Tab 2 ====================
with tab_grill:
    st.markdown("#### ⚔️ 模拟面试拷打（独立功能）")
    st.caption("面试官会看你的项目材料，一轮轮追问。每一轮你回答 → 面试官点评 + 追问 + 打分。")
    br = st.session_state.briefres
    if not br or not br.ready:
        st.info("请先在「生成复习报告」里生成一次报告，再回来开始面试。")
    else:
        llm = get_llm()
        target: JobTarget = st.session_state.target or JobTarget()
        st.caption(f"本场求职目标：{target.label()}（与最近一次生成报告时填写的一致）")
        if llm:
            if st.session_state.session is None:
                if st.button("🎬 开始模拟面试", type="primary"):
                    sess = InterviewSession(material=br.material_text(), target=target, llm=llm)
                    with st.spinner("面试官正在看你的项目……"):
                        sess.start()
                    st.session_state.session = sess
                    st.rerun()
            else:
                sess: InterviewSession = st.session_state.session
                prog_text = f"第 {sess.round} 轮"
                if sess.scores:
                    prog_text += f" · 平均分 {sum(sess.scores) / len(sess.scores):.1f}"
                st.progress(min(sess.round / 8, 1.0), text=prog_text)

                for role, content in sess.history:
                    if role == "interviewer":
                        with st.chat_message("assistant", avatar="⚔️"):
                            st.markdown(content)
                    else:
                        with st.chat_message("user"):
                            st.markdown(content)

                ans = st.chat_input("你的回答（尽量口语化，像在面试现场）")
                if ans:
                    with st.spinner("面试官在评估……"):
                        sess.answer(ans)
                    st.rerun()

                cc = st.columns(2)
                if cc[0].button("⏹ 结束并生成小结"):
                    st.markdown(sess.summary())
                    st.download_button("⬇️ 下载面试小结",
                                       sess.summary().encode("utf-8"),
                                       file_name="模拟面试小结.md", mime="text/markdown")
                if cc[1].button("🔄 重开一场"):
                    st.session_state.session = None
                    st.rerun()
