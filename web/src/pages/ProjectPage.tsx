import { type ReactNode, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, ApiError, message, type Project } from '../api'
import { ErrorText, formatSize, formatTime, LoadError, PaperPage } from '../ui'
import { ProjectHead } from './ProjectHead'
import { ProjectForm } from './ProjectForm'

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="mt-11">
    <h2 className="border-b border-hair pb-2">{title}</h2>
    <div className="mt-4 whitespace-pre-wrap [overflow-wrap:anywhere]">{children}</div>
  </section>
)

export function ProjectPage({ edit = false }: { edit?: boolean }) {
  const id = Number(useParams().id)
  const navigate = useNavigate()
  const [project, setProject] = useState<Project | null>(null)
  const [error, setError] = useState('')
  const [missing, setMissing] = useState(false)   // 项目不存在，再试也没用
  const [tries, setTries] = useState(0)
  const [confirming, setConfirming] = useState(false)

  useEffect(() => {
    let stale = false
    setProject(null)
    setError('')
    api.project(id).then((p) => { if (!stale) setProject(p) }, (e) => {
      if (stale) return
      setError(message(e))
      setMissing(e instanceof ApiError && e.status === 404)
    })
    return () => { stale = true }
  }, [id, tries])

  async function remove() {
    try {
      await api.remove(id)
      navigate('/', { replace: true })
    } catch (e) {
      setError(message(e))
      setConfirming(false)
    }
  }

  if (edit && project) return <PaperPage back={{ to: `/p/${id}/material`, text: '材料' }}><ProjectForm project={project} /></PaperPage>
  return (
    <PaperPage back={{ to: '/', text: '所有项目' }}>
      {error && !project && !missing ? <LoadError text={error} retry={() => setTries(tries + 1)} /> : <ErrorText>{error}</ErrorText>}
      {project && (
        <>
          <ProjectHead id={id} name={project.name} />
          <p className="mt-6 text-ink2">{project.role ? `${project.role}，` : ''}更新于{formatTime(project.updated_at)}</p>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            {confirming ? (
              <>
                <p className="w-full">删掉之后找不回来，上传的文件也会一起删掉。</p>
                <button className="btn danger" onClick={remove}>确定删除</button>
                <button className="btn" onClick={() => setConfirming(false)}>先不删</button>
              </>
            ) : (
              <>
                <Link className="btn" to={`/p/${id}/edit`}>修改材料</Link>
                <button className="btn" onClick={() => setConfirming(true)}>删除项目</button>
              </>
            )}
          </div>
          {project.description && <Part title="项目介绍">{project.description}</Part>}
          {project.files.length > 0 && (
            <Part title="代码和文档">
              <ul>
                {project.files.map((f) => (
                  <li key={f.id} className="flex gap-4 py-0.5"><span className="min-w-0 truncate">{f.name}</span><span className="text-ink2">{formatSize(f.size)}</span></li>
                ))}
              </ul>
            </Part>
          )}
          {project.jd && <Part title="招聘 JD">{project.jd}</Part>}
          {project.note && <Part title="补充说明">{project.note}</Part>}
        </>
      )}
    </PaperPage>
  )
}
