import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, message, type ProjectSummary } from '../api'
import { formatTime, LoadError } from '../ui'

const describe = (p: ProjectSummary) =>
  [p.chars ? `${p.chars.toLocaleString()} 字介绍` : '', p.files ? `${p.files} 个文件` : ''].filter(Boolean).join('，')
const target = (p: ProjectSummary) => [p.role, p.has_jd ? '已附 JD' : ''].filter(Boolean).join(' · ') || '没填目标岗位'

export function Home() {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null)
  const [error, setError] = useState('')
  const load = () => { setError(''); api.projects().then(setProjects, (e) => setError(message(e))) }
  useEffect(load, [])

  if (error) return <section className="sheet"><LoadError text={error} retry={load} /></section>
  if (!projects) return <section className="sheet min-h-52" aria-busy="true" />
  const [latest, ...rest] = projects
  return (
    <>
      {latest && (
        <section className="sheet">
          <h2>{latest.name}</h2>
          <p className="mt-1 text-[15px] text-ink2">{target(latest)}</p>
          <p className="mt-2.5">{describe(latest)}，更新于{formatTime(latest.updated_at)}。</p>
          <div className="do"><Link className="btn main" to={`/p/${latest.id}`}>{latest.has_report ? '看报告' : '打开'}</Link></div>
        </section>
      )}
      <section className="sheet">
        <h2>{latest ? '新项目' : '先放一个项目进来'}</h2>
        <p className="mt-1 text-[15px] text-ink2">粘贴项目介绍，或者上传代码压缩包。</p>
        <div className="do"><Link className={latest ? 'btn' : 'btn main'} to="/new">添加项目</Link></div>
      </section>
      {rest.length > 0 && (
        <section className="sheet col-span-full !py-2">
          <h2 className="sr-only">其他项目</h2>
          <ul className="divide-y divide-hair">
            {rest.map((p) => (
              <li key={p.id}>
                <Link to={`/p/${p.id}`} className="group flex flex-wrap items-baseline gap-x-4 py-3">
                  <span className="font-medium underline-offset-4 group-hover:underline">{p.name}</span>
                  <span className="text-[15px] text-ink2">{target(p)}</span>
                  <span className="ml-auto text-[14.5px] text-ink2">{formatTime(p.updated_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
