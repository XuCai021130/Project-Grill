import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { TimeSwitch } from './lake/Lake'

/** 除首页以外的页面：顶上一条窗景，下面是纸。 */
export function PaperPage({ back, wide, children }: { back: { to: string; text: string }; wide?: boolean; children: ReactNode }) {
  return (
    <>
      <header className="strip" data-lake="area">
        <i className="frame top" />
        <Link className="back" to={back.to}>← {back.text}</Link>
        <TimeSwitch />
        <div className="sill" data-lake="edge" />
      </header>
      <main className={wide ? 'paper wide' : 'paper'}>{children}</main>
    </>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="font-medium">{label}</span>
      {hint && <span className="mb-2 block text-[14.5px] leading-relaxed text-ink2">{hint}</span>}
      <span className={hint ? 'block' : 'mt-1.5 block'}>{children}</span>
    </label>
  )
}

export const ErrorText = ({ children }: { children: ReactNode }) =>
  children ? <p role="alert" className="font-medium text-warn">{children}</p> : null

export const LoadError = ({ text, retry }: { text: string; retry: () => void }) => (
  <div>
    <ErrorText>{text}</ErrorText>
    <button className="btn mt-4" onClick={retry}>再试一次</button>
  </div>
)

export function formatSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** 今天 21:40 / 昨天 21:40 / 12月3日 / 2025年12月3日 */
export function formatTime(iso: string, now = new Date()) {
  const d = new Date(iso)
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5)
  const clock = `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
  if (days === 0) return `今天 ${clock}`
  if (days === 1) return `昨天 ${clock}`
  const date = `${d.getMonth() + 1}月${d.getDate()}日`
  return d.getFullYear() === now.getFullYear() ? date : `${d.getFullYear()}年${date}`
}
