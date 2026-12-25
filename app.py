"""商汤小浣熊 · 自由创新赛 demo —— 项目拷打助手（第一版）

运行： streamlit run app.py
流程： 上传 1~N 份材料 → 填目标岗位 / 粘贴 JD（选填）→ 勾选要的报告 → 生成 → 面试前复习
      材料没变、只改了岗位或 JD 时，复用已有项目档案，只重新生成报告
独立入口：⚔️ 模拟面试拷打
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile

import streamlit as st

from core.brief import BriefResult, build_brief, materials_signature
from core.config import default_settings
from core.interviewer import InterviewSession
from core.llm import LLM, est_tokens
from core.reports import REPORT_TYPES, bundle_to_markdown, generate_reports
from core.scanner import ScanResult, safe_extract_zip, scan_project
from core.target import JD_MAX_CHARS, JobTarget

st.set_page_config(page_title="项目拷打助手", page_icon="🥊", layout="wide")

# ---------------- session state ----------------
for k, v in {"scan": None, "briefres": None, "bundle": None, "session": None,
             "meta": {}, "uploaded_sig": None, "target": None}.items():
    if k not in st.session_state:
        st.session_state[k] = v


def get_llm() -> LLM | None:
    cfg = default_settings()
    if not cfg.api_key:
        st.error("未检测到 OPENAI_API_KEY。请在 .env 中配置（见 .env.example），然后重启。")
        return None
    return LLM(cfg.api_key, cfg.base_url, cfg.model)


def get_map_llm(main: LLM) -> LLM:
    """逐文件摘要用的模型；MAP_MODEL 与主模型相同时直接复用。"""
    cfg = default_settings()
    if cfg.map_model == cfg.model:
        return main
    return LLM(cfg.api_key, cfg.base_url, cfg.map_model)


# ---------------- 侧边栏 ----------------
with st.sidebar:
    st.markdown("### 🥊 项目拷打助手")
    st.caption("面试前 5 分钟，把项目捡回来。")
    cfg = default_settings()
    st.markdown("---")
    st.markdown("**模型**")
    st.caption(f"主模型（档案/报告/面试）：{cfg.model}")
    st.caption(f"摘要模型（逐文件阅读）：{cfg.map_model}")
    st.caption(f"`{cfg.base_url or 'openai official'}`")
    st.markdown("**控制**")
    if st.button("🔄 清空当前结果", use_container_width=True):
        for k in ["scan", "briefres", "bundle", "session", "meta", "uploaded_sig", "target"]:
            st.session_state[k] = None if k != "meta" else {}
        st.rerun()

    if st.session_state.briefres:
        br: BriefResult = st.session_state.briefres
        st.markdown("---")
        st.markdown("**本次处理**")
        st.caption(f"精读文件 {len(br.included_files)} 个 / 跳过 {len(br.skipped_files)} 个")
        st.caption(f"估算消耗 ≈ {br.tokens_used} tokens")
        with st.expander("查看纳入/跳过清单"):
            st.write("**纳入**")
            st.write("\n".join(f"- {p}" for p in br.included_files) or "—")
            st.write("**跳过**")
            st.write("\n".join(f"- {p}" for p in br.skipped_files) or "—")
            for n in br.notes:
                st.warning(n)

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
        sig = materials_signature(
            up_zip.getvalue() if up_zip else None,
            [(d.name, d.getvalue()) for d in (up_docs or [])],
            pasted, user_note,
        )
        prev: BriefResult | None = st.session_state.briefres
        reuse = (sig == st.session_state.uploaded_sig and prev is not None
                 and prev.brief and not prev.brief.get("_raw"))
        log = st.empty()

        def cb(stage, msg):
            log.caption(msg)

        if reuse:
            br = prev
        else:
            tmp = tempfile.mkdtemp(prefix="grill_")
            root = os.path.join(tmp, "proj")
            os.makedirs(root, exist_ok=True)

            if up_zip:
                zp = os.path.join(tmp, "upload.zip")
                with open(zp, "wb") as f:
                    f.write(up_zip.getbuffer())
                with st.spinner("解压并扫描项目骨架……"):
                    safe_extract_zip(zp, root)
            # 文档类材料抓到临时文件后并入扫描目录，便于统一处理
            if up_docs:
                for d in up_docs:
                    safe_name = os.path.basename(d.name)
                    with open(os.path.join(root, safe_name), "wb") as f:
                        f.write(d.getbuffer())

            with st.spinner("扫描项目骨架（零 token）……"):
                scan = scan_project(root, max_files=cfg.max_files, tree_max_lines=cfg.tree_max_lines)
            st.session_state.scan = scan

            with st.spinner("正在逐文件阅读并压缩成项目档案（map → reduce）……"):
                br = build_brief(scan, llm, cfg, user_note=user_note,
                                 pasted_text=pasted if pasted.strip() else "", progress_cb=cb,
                                 map_llm=get_map_llm(llm))
            st.session_state.briefres = br
            st.session_state.uploaded_sig = sig

        st.session_state.target = target

        with st.spinner("正在生成报告……"):
            bundle = generate_reports(br.brief, target, sel_types, llm,
                                      progress_cb=lambda m: log.caption(m))
        st.session_state.bundle = bundle
        st.session_state.meta = {
            "project_name": br.brief.get("project_name", "未命名项目"),
            "target": target.label(),
            "time": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "n_included": len(br.included_files),
            "n_skipped": len(br.skipped_files),
            "reused": reuse,
        }
        st.session_state.session = None
        log.empty()
        st.success("生成完成。")
        st.rerun()

    # ---- 展示结果 ----
    br: BriefResult | None = st.session_state.briefres
    bundle = st.session_state.bundle

    if br and br.brief and not br.brief.get("_raw"):
        with st.expander("🧩 项目档案 ProjectBrief（后续所有产出的唯一依据，可审阅）", expanded=False):
            st.json(br.brief)

    if bundle:
        st.markdown("---")
        meta = st.session_state.meta or {}
        st.markdown(f"### 结果 · {meta.get('project_name', '')}")
        st.caption(f"求职目标：{meta.get('target', '')} ｜ {meta.get('time', '')} ｜ "
                   f"纳入 {meta.get('n_included', 0)} / 跳过 {meta.get('n_skipped', 0)}")
        if meta.get("reused"):
            st.info("项目材料没变，这次复用了已有的项目档案，只按新的岗位 / JD 重新生成了报告。")

        for t in bundle.selected:
            st.markdown("---")
            st.markdown(f"## {REPORT_TYPES[t]}")
            if t in bundle.errors:
                st.error(bundle.errors[t])
                continue
            st.markdown(bundle.contents.get(t, ""))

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
    st.caption("用上面生成的项目档案开一场多轮追问。每一轮你回答 → 面试官点评 + 追问 + 打分。")
    br = st.session_state.briefres
    if not br or not br.brief or br.brief.get("_raw"):
        st.info("请先在左侧/上面的「生成复习报告」里完成一次项目档案生成，再回来开始拷打。")
    else:
        llm = get_llm()
        target: JobTarget = st.session_state.target or JobTarget()
        st.caption(f"本场求职目标：{target.label()}（与最近一次生成报告时填写的一致）")
        if llm:
            if st.session_state.session is None:
                if st.button("🎬 开始模拟面试", type="primary"):
                    sess = InterviewSession(brief=br.brief, target=target, llm=llm)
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
