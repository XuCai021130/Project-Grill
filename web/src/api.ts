/** 和后端说话的地方。出错时一律抛 ApiError，message 可以直接给用户看。 */
export interface ProjectSummary {
  id: number
  name: string
  role: string
  has_jd: boolean
  chars: number
  files: number
  created_at: string
  updated_at: string
}
export interface ProjectFile { id: number; name: string; kind: 'zip' | 'doc'; size: number }
export interface ProjectText { name: string; description: string; role: string; jd: string; note: string }
export interface Project extends ProjectText { id: number; files: ProjectFile[]; created_at: string; updated_at: string }

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

let onLoggedOut = () => {}
/** 登录过期时，任何一个请求都会触发它，回到登录页。 */
export const setLoggedOutHandler = (f: () => void) => { onLoggedOut = f }

async function call<T>(method: string, path: string, body?: FormData | object): Promise<T> {
  const init: RequestInit = body instanceof FormData || !body
    ? { method, body }
    : { method, body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } }
  const send = () => fetch(`/api${path}`, init)
  let res: Response
  try {
    // 连接偶尔会断一下。只读的请求再试一次没有副作用；会改数据的不自动重试，免得提交两遍
    res = await (method === 'GET' ? send().catch(async (e) => {
      console.warn('请求中断，重试一次', path, e)
      await new Promise((r) => setTimeout(r, 400))
      return send()
    }) : send())
  } catch (e) {
    console.warn('请求失败', method, path, e)
    throw new ApiError('连不上服务，看看启动它的那个窗口是不是关了。', 0)
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (res.ok) return data as T
  if (res.status === 401 && path !== '/login') onLoggedOut()
  const detail = data && typeof data.detail === 'string' ? data.detail : `出了点问题（${res.status}），请再试一次。`
  throw new ApiError(detail, res.status)
}

function form(text: ProjectText, files: File[], remove: number[] = []) {
  const f = new FormData()
  for (const [k, v] of Object.entries(text)) f.append(k, v)
  files.forEach((x) => f.append('files', x))
  remove.forEach((id) => f.append('remove_files', String(id)))
  return f
}

export const api = {
  me: () => call<{ username: string }>('GET', '/me'),
  login: (username: string, password: string) => call<{ username: string }>('POST', '/login', { username, password }),
  logout: () => call<void>('POST', '/logout'),
  projects: () => call<ProjectSummary[]>('GET', '/projects'),
  project: (id: number) => call<Project>('GET', `/projects/${id}`),
  create: (text: ProjectText, files: File[]) => call<Project>('POST', '/projects', form(text, files)),
  update: (id: number, text: ProjectText, files: File[], remove: number[]) =>
    call<Project>('PUT', `/projects/${id}`, form(text, files, remove)),
  remove: (id: number) => call<void>('DELETE', `/projects/${id}`),
}

export const message = (e: unknown) => (e instanceof Error ? e.message : '出了点问题，请再试一次。')
