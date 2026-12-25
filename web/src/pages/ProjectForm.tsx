import { type DragEvent, type FormEvent, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, message, type Project, type ProjectText } from '../api'
import { ErrorText, Field, formatSize } from '../ui'

const EMPTY: ProjectText = { name: '', description: '', role: '', jd: '', note: '' }
const JD_MAX = 3000 // 和 core/target.py 一致，多出来的部分不会用
const DRAFT = 'grill-draft'

function loadDraft(): ProjectText {
  try { return { ...EMPTY, ...JSON.parse(sessionStorage.getItem(DRAFT) ?? '{}') } } catch { return EMPTY }
}

/** 新建和修改共用。新建时写到一半离开，回来还在。 */
export function ProjectForm({ project }: { project?: Project }) {
  const navigate = useNavigate()
  const [text, setText] = useState<ProjectText>(() => {
    if (!project) return loadDraft()
    const { name, description, role, jd, note } = project
    return { name, description, role, jd, note }
  })
  const [added, setAdded] = useState<File[]>([])
  const [removed, setRemoved] = useState<number[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)
  const picker = useRef<HTMLInputElement>(null)

  useEffect(() => { if (!project) sessionStorage.setItem(DRAFT, JSON.stringify(text)) }, [project, text])

  const kept = (project?.files ?? []).filter((f) => !removed.includes(f.id))
  const field = (k: keyof ProjectText) => ({
    value: text[k],
    onChange: (e: { target: { value: string } }) => setText({ ...text, [k]: e.target.value }),
  })

  function addFiles(list: FileList | null) {
    const files = [...(list ?? [])]
    const bad = files.find((f) => !/\.(zip|md|markdown|txt)$/i.test(f.name))
    setError(bad ? `「${bad.name}」暂时读不了，只支持 .zip、.md 和 .txt。` : '')
    const good = files.filter((f) => /\.(zip|md|markdown|txt)$/i.test(f.name))
    // 重新选了同名文件，就用新的换掉旧的
    setAdded((old) => [...old.filter((o) => !good.some((g) => g.name === o.name)), ...good])
    setRemoved((old) => [...old, ...kept.filter((k) => good.some((g) => g.name === k.name)).map((k) => k.id)])
  }

  function drop(e: DragEvent) {
    e.preventDefault()
    setOver(false)
    addFiles(e.dataTransfer.files)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!text.description.trim() && !added.length && !kept.length) {
      setError('至少写一段项目介绍，或者上传一个文件。')
      return
    }
    setBusy(true)
    setError('')
    try {
      const saved = project ? await api.update(project.id, text, added, removed) : await api.create(text, added)
      if (!project) sessionStorage.removeItem(DRAFT)
      navigate(`/p/${saved.id}`, { replace: true })
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }

  const rows = [
    ...kept.map((f) => ({ key: `k${f.id}`, name: f.name, size: f.size, remove: () => setRemoved([...removed, f.id]) })),
    ...added.map((f) => ({ key: `n${f.name}`, name: f.name, size: f.size, remove: () => setAdded(added.filter((x) => x !== f)) })),
  ]

  return (
    <form onSubmit={submit} className="grid gap-7">
      <h1>{project ? '修改材料' : '新项目'}</h1>

      <Field label="项目介绍" hint="简历里的项目段落、README，或者自己写一段都行。数字和指标尽量写上，报告只会讲你写过的事。">
        <textarea className="input" rows={10} {...field('description')} autoFocus={!project} />
      </Field>

      <div>
        <p className="font-medium">代码或文档</p>
        <p className="mb-2 text-[14.5px] leading-relaxed text-ink2">
          代码打包成 .zip，文档用 .md 或 .txt。配置文件里如果有密码或密钥，先删掉再打包，内容会发给模型。
        </p>
        <div
          onDragOver={(e) => { e.preventDefault(); setOver(true) }}
          onDragLeave={() => setOver(false)}
          onDrop={drop}
          className={`rounded-md border border-dashed px-4 py-3 ${over ? 'border-accent bg-accent/10' : 'border-ink2/60'}`}
        >
          {rows.length > 0 && (
            <ul className="mb-3 divide-y divide-hair">
              {rows.map((f) => (
                <li key={f.key} className="flex items-center gap-3 py-1.5">
                  <span className="min-w-0 flex-1 truncate">{f.name}</span>
                  <span className="text-[14.5px] text-ink2">{formatSize(f.size)}</span>
                  <button type="button" onClick={f.remove} aria-label={`移除 ${f.name}`} className="px-2 py-1 text-[14.5px] text-accent underline-offset-4 hover:underline">移除</button>
                </li>
              ))}
            </ul>
          )}
          <button type="button" className="btn" onClick={() => picker.current?.click()}>选择文件</button>
          <span className="ml-3 text-[14.5px] text-ink2 max-sm:hidden">也可以拖到这里</span>
          <input ref={picker} type="file" multiple hidden accept=".zip,.md,.markdown,.txt"
            onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
        </div>
      </div>

      <Field label="目标岗位（选填）" hint="决定出题和追问的侧重点。">
        <input className="input" placeholder="比如：Java 后端实习、Agent 开发" {...field('role')} />
      </Field>
      <Field label="招聘 JD（选填）" hint={text.jd.trim().length > JD_MAX
        ? <span className="text-warn">现在 {text.jd.trim().length} 字，只会用前 {JD_MAX} 字。</span>
        : '把招聘原文粘贴进来，会多出 JD 里有、你项目里没有的题。'}>
        <textarea className="input" rows={5} {...field('jd')} />
      </Field>
      <Field label="补充说明（选填）">
        <input className="input" placeholder="比如：我是校招，重点讲检索这块" {...field('note')} />
      </Field>
      <Field label="项目名（选填）" hint="不填就从介绍里取。">
        <input className="input" maxLength={60} {...field('name')} />
      </Field>

      <ErrorText>{error}</ErrorText>
      <div className="flex gap-3">
        <button className="btn main" disabled={busy}>{busy ? '正在保存' : '保存'}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => navigate(project ? `/p/${project.id}/material` : '/')}>取消</button>
      </div>
    </form>
  )
}
