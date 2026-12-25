import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, ApiError, type Card, type Kind, message, type Project } from '../api'
import { Markdown, Todos } from '../report/Markdown'
import { collectTodos, type Section, split } from '../report/parse'
import { Receipt } from '../report/Receipt'
import { jump, Toc, type TocItem } from '../report/Toc'
import { type LivePart, useReports } from '../report/useReports'
import { ErrorText, formatTime, LoadError, PaperPage } from '../ui'
import { ProjectHead } from './ProjectHead'

const KINDS: [Kind, string][] = [['arch', '架构梳理'], ['hard', '难点与亮点'], ['grill_q', '八股']]
const LEVELS = ['必答', '高频', '加分', 'JD 要求', 'JD 加分'] // 和 core/cards.py 一致

export function ReportPage() {
  const id = Number(useParams().id)
  const [project, setProject] = useState<Project | null>(null)
  const [failed, setFailed] = useState<unknown>(null)
  const [tries, setTries] = useState(0)
  useEffect(() => {
    let stale = false
    setProject(null)
    setFailed(null)
    api.project(id).then((p) => { if (!stale) setProject(p) }, (e) => { if (!stale) setFailed(e) })
    return () => { stale = true }
  }, [id, tries])

  return (
    <PaperPage wide back={{ to: '/', text: '所有项目' }}>
      {failed ? (
        <div className="page column">
          {failed instanceof ApiError && failed.status === 404 ? <ErrorText>{message(failed)}</ErrorText>
            : <LoadError text={message(failed)} retry={() => setTries(tries + 1)} />}
        </div>
      ) : project ? <Reports key={id} project={project} /> : <div className="page column" />}
    </PaperPage>
  )
}

function Reports({ project }: { project: Project }) {
  const { state, live, error, refresh, generate, stop, confirm } = useReports(project.id)
  const [editing, setEditing] = useState<string | null>(null)
  const [asking, setAsking] = useState(false) // 问一句「重写会替换现在这份」
  const [problem, setProblem] = useState('')
  const running = state?.running ?? false

  useEffect(() => {
    document.title = running ? `正在写 · ${project.name}` : `${project.name} · 面试官请就位`
    return () => { document.title = '面试官请就位' }
  }, [running, project.name])

  // 每一份显示哪个版本：正在写的有内容了就用新的，还没出字时先留着旧的
  const shown = (kind: Kind) => {
    const now = live?.parts[kind], saved = state?.reports[kind]
    const useLive = now && (now.text || now.cards.length > 0) && now.status !== 'error'
    return {
      text: useLive ? now.text : saved?.content ?? '',
      cards: useLive ? now.cards : saved?.cards ?? [],
      writing: now?.status === 'writing', waiting: now?.status === 'waiting',
      error: now?.status === 'error' ? now.error : running ? '' : state?.errors[kind] ?? '',
    }
  }
  const arch = shown('arch'), hard = shown('hard'), quiz = shown('grill_q')
  const archDoc = useMemo(() => split('arch', arch.text, arch.writing), [arch.text, arch.writing])
  const hardDoc = useMemo(() => split('hard', hard.text, hard.writing), [hard.text, hard.writing])
  const { docs, todos } = useMemo(() => collectTodos([archDoc, hardDoc]), [archDoc, hardDoc])
  const answers = useMemo(() => new Map(state?.confirmed.map((c) => [c.question, c.answer])), [state?.confirmed])
  const marks = useMemo(() => ({ todos, answers, open: setEditing }), [todos, answers])

  if (!state) return <div className="page column"><ProjectHead id={project.id} name={project.name} />{error && <div className="mt-8"><LoadError text={error} retry={refresh} /></div>}</div>

  async function start(kinds?: Kind[]) {
    setAsking(false)
    setProblem(await generate(kinds))
  }
  const saved = Object.values(state.reports)
  const nothing = !running && saved.length === 0 && Object.keys(state.errors).length === 0
  const groups = LEVELS.map((level) => ({ level, cards: quiz.cards.filter((c) => c.level === level) })).filter((g) => g.cards.length)

  const toc: TocItem[] = KINDS.flatMap(([kind, title], i): TocItem[] => [
    { id: kind, level: 1, title, note: kind === 'grill_q' && quiz.cards.length ? `${quiz.cards.length} 题` : undefined },
    ...(kind === 'grill_q' ? groups.map((g): TocItem => ({ id: `quiz-${g.level}`, level: 2, title: g.level, note: `${g.cards.length} 题` }))
      : docs[i].filter((s) => s.title).map((s): TocItem => ({ id: s.id, level: s.level as 2 | 3, title: s.title }))),
  ])
  const left = todos.filter((t) => !answers.has(t.question)).length

  const status = running ? (
    <Progress live={live} stop={async () => setProblem(await stop())} />
  ) : nothing ? null : (
    <>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        {saved.length > 0 && <span className="text-ink2">{formatTime(saved.map((r) => r.created_at).sort().at(-1)!)}写的</span>}
        {left > 0 && <button type="button" className="link" onClick={() => jump('receipt')}>还有 {left} 处待确认</button>}
        <button type="button" className="link" onClick={() => setAsking(true)}>重新写</button>
        {saved.length > 0 && <a className="link" href={`/api/projects/${project.id}/report.md`} download>下载 Markdown</a>}
      </div>
      {asking && (
        <div className="note">
          <p>会把三份都重写一遍，写完后替换现在的。中途停下，没写完的保留原样。</p>
          <div className="flex gap-3"><button className="btn main" onClick={() => start()}>重新写</button><button className="btn" onClick={() => setAsking(false)}>先不</button></div>
        </div>
      )}
      {!asking && saved.some((r) => r.stale === 'input') && (
        <div className="note">
          <p>你改过材料或目标岗位，下面还是改之前写的。</p>
          <button className="btn main" onClick={() => start()}>按新的重写</button>
        </div>
      )}
    </>
  )

  return (
    <Todos value={marks}>
      <div className={nothing ? undefined : 'report'}>
        {!nothing && <Toc items={toc} />}
        <div className={nothing ? 'page column' : 'page'}>
          <ProjectHead id={project.id} name={project.name} />
          <div className="mt-6 grid gap-4">
            {status}
            {!running && <ErrorText>{problem || state.error || error}</ErrorText>}
            {running && <ErrorText>{problem}</ErrorText>}
          </div>
          {nothing ? <Begin project={project} start={() => start()} /> : (
            <article className="doc">
              <Part kind="arch" title="架构梳理" {...arch} empty={!arch.text} retry={() => start(['arch'])} running={running}>
                <Sections list={docs[0]} />
              </Part>
              <Part kind="hard" title="难点与亮点" {...hard} empty={!hard.text} retry={() => start(['hard'])} running={running}>
                <Sections list={docs[1]} />
              </Part>
              <Part kind="grill_q" title="八股" {...quiz} empty={!quiz.cards.length} retry={() => start(['grill_q'])} running={running}>
                <p className="text-ink2">先自己答一遍，再点开看要点。</p>
                {groups.map((g) => (
                  <section key={g.level}>
                    <h3 id={`quiz-${g.level}`}>{g.level}</h3>
                    {g.cards.map((c) => <Question key={c.question} card={c} />)}
                  </section>
                ))}
              </Part>
              {state.files && state.files.included.length + state.files.skipped.length > 1 && (
                <details className="files">
                  <summary>这份报告读了 {state.files.included.length} 个文件，跳过 {state.files.skipped.length} 个</summary>
                  <p>{state.files.included.join('、')}</p>
                  {state.files.skipped.length > 0 && <p>跳过：{state.files.skipped.join('、')}</p>}
                </details>
              )}
            </article>
          )}
        </div>
        {!nothing && todos.length + answers.size > 0 && (
          <Receipt name={project.name} todos={todos} answers={answers} editing={editing} setEditing={setEditing} confirm={confirm}
            canRewrite={saved.some((r) => r.stale === 'confirmed')} rewrite={() => start(['arch', 'hard'])} busy={running} />
        )}
      </div>
    </Todos>
  )
}

function Begin({ project, start }: { project: Project; start: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const code = project.files.some((f) => f.kind === 'zip')
  return (
    <div className="mt-8">
      <p>{code ? '先读一遍代码，再写三样东西' : '看完你的介绍，写三样东西'}：</p>
      <ul className="mt-3 grid gap-1.5">
        <li><b>架构梳理</b>　几分钟把项目捡回来，附架构图、30 秒和 3 分钟的讲法</li>
        <li><b>难点与亮点</b>　面试官会怎么深挖，你怎么答</li>
        <li><b>八股</b>　只考你项目里用到的技术{project.jd ? '，再加上 JD 要求、你没用过的' : ''}</li>
      </ul>
      <button className="btn main mt-6" disabled={busy} onClick={() => { setBusy(true); void start().finally(() => setBusy(false)) }}>开始写</button>
      {!project.role && !project.jd && (
        <p className="mt-4 text-[15px] text-ink2">还没填目标岗位和 JD，会按项目本身的技术来写。<Link className="link" to={`/p/${project.id}/edit`}>去填一下</Link></p>
      )}
    </div>
  )
}

function Progress({ live, stop }: { live: ReturnType<typeof useReports>['live']; stop: () => void }) {
  const [stopping, setStopping] = useState(false)
  const reading = live?.reading
  const text = live?.lost ? '连接断了，正在重新连上。已经写好的不会丢。'
    : reading ? (reading.total ? `正在读代码，读完 ${reading.done} 个，共 ${reading.total} 个` : '正在打开压缩包')
      : '正在写。刷新或离开这一页都不会断。'
  return (
    <div className="note" role="status">
      <p>{text}</p>
      {!!reading?.total && <progress max={reading.total} value={reading.done} />}
      <button className="btn" disabled={stopping} onClick={() => { setStopping(true); stop() }}>{stopping ? '正在停' : '停下'}</button>
    </div>
  )
}

function Part({ kind, title, writing, waiting, error, empty, running, retry, children }: Pick<LivePart, 'error'> & {
  kind: Kind; title: string; writing: boolean; waiting: boolean; empty: boolean; running: boolean; retry: () => void; children: ReactNode
}) {
  return (
    <section aria-busy={writing || waiting}>
      <h2 id={kind}>{title}{(writing || waiting) && <small>{writing ? '正在写' : '等着写'}</small>}</h2>
      {error && <div className="note"><ErrorText>{empty ? '这份没写成。' : '重写没成功，下面是原来的。'}{error}</ErrorText>{!running && <button className="btn" onClick={retry}>再写一次</button>}</div>}
      {!empty ? children : !error && !running && <div className="note"><p>这份还没写。</p><button className="btn" onClick={retry}>写这份</button></div>}
    </section>
  )
}

const Sections = ({ list }: { list: Section[] }) => list.map((s) => (
  <section key={s.id}>
    {s.level === 2 && <h3 id={s.id}>{s.title}</h3>}
    {s.level === 3 && <h4 id={s.id}>{s.title}</h4>}
    <Markdown text={s.body} />
  </section>
))

const Question = ({ card }: { card: Card }) => (
  <details className="quiz">
    <summary>{card.question}</summary>
    <ul>{card.points.map((p) => <li key={p}>{p}</li>)}</ul>
    {card.anchor && <p><b>{card.level.startsWith('JD') ? '怎么接到你的项目' : '在你的项目里'}</b>　{card.anchor}</p>}
  </details>
)
