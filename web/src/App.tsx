import { useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, ApiError, message, setLoggedOutHandler } from './api'
import { Lake } from './lake/Lake'
import { Cafe } from './pages/Cafe'
import { Home } from './pages/Home'
import { Login } from './pages/Login'
import { ProjectForm } from './pages/ProjectForm'
import { ProjectPage } from './pages/ProjectPage'
import { ReportPage } from './pages/ReportPage'
import { LoadError, PaperPage } from './ui'

export function App() {
  // undefined：还不知道有没有登录；null：没登录
  const [user, setUser] = useState<string | null | undefined>(undefined)
  const [error, setError] = useState('')
  const { pathname } = useLocation()
  const navigate = useNavigate()

  function checkLogin() {
    setError('')
    api.me().then((u) => setUser(u.username), (e) => {
      if (!(e instanceof ApiError && e.status === 401)) setError(message(e))
    })
  }
  useEffect(() => {
    setLoggedOutHandler(() => setUser(null))
    checkLogin()
  }, [])
  useEffect(() => { scrollTo({ top: 0, behavior: 'instant' }) }, [pathname])

  async function logout() {
    await api.logout().catch(() => {})
    setUser(null)
    navigate('/')
  }

  // 登录页和首页是同一张桌子，登录后只换桌上的纸，湖景不闪
  const onDesk = !user || pathname === '/'
  return (
    <>
      <Lake />
      {onDesk ? (
        <Cafe foot={user && <><span>{user}</span><button onClick={logout}>退出登录</button></>}>
          {error ? <section className="sheet"><LoadError text={error} retry={checkLogin} /></section>
            : user === undefined ? null
              : user ? <Home /> : <Login onLogin={setUser} />}
        </Cafe>
      ) : (
        <Routes>
          <Route path="/new" element={<PaperPage back={{ to: '/', text: '所有项目' }}><ProjectForm /></PaperPage>} />
          <Route path="/p/:id" element={<ReportPage />} />
          <Route path="/p/:id/material" element={<ProjectPage />} />
          <Route path="/p/:id/edit" element={<ProjectPage edit />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      )}
    </>
  )
}
