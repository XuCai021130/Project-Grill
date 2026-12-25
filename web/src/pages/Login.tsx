import { type FormEvent, useState } from 'react'
import { api, message } from '../api'
import { ErrorText, Field } from '../ui'

export function Login({ onLogin }: { onLogin: (username: string) => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    setBusy(true)
    setError('')
    try {
      onLogin((await api.login(String(data.get('username')), String(data.get('password')))).username)
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }

  return (
    <form className="sheet gap-4" onSubmit={submit}>
      <h2>登录</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="用户名"><input className="input" name="username" autoComplete="username" required autoFocus /></Field>
        <Field label="密码"><input className="input" name="password" type="password" autoComplete="current-password" required /></Field>
      </div>
      <ErrorText>{error}</ErrorText>
      <div className="do !pt-1"><button className="btn main" disabled={busy}>{busy ? '正在登录' : '登录'}</button></div>
    </form>
  )
}
