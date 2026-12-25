import { useCallback, useEffect, useState } from 'react'
import { api, message, type Card, type Kind, type ReportState } from '../api'

export interface LivePart { status: 'waiting' | 'writing' | 'done' | 'error'; text: string; cards: Card[]; error: string }
export interface Live {
  reading: { done: number; total: number } | null
  parts: Partial<Record<Kind, LivePart>>
  lost: boolean // 连接断了，浏览器正在自动重连
}
interface News { first: boolean; ended?: boolean; reading?: Live['reading']; parts?: Partial<Record<Kind, LivePart>> }

const START: Live = { reading: null, parts: {}, lost: false }

function merge(old: Live, news: News): Live {
  const base = news.first ? START : old // 每次连上都会从头推一遍
  const parts = { ...base.parts }
  for (const [k, p] of Object.entries(news.parts ?? {}) as [Kind, LivePart][]) {
    parts[k] = { ...p, text: (parts[k]?.text ?? '') + p.text, cards: [...(parts[k]?.cards ?? []), ...p.cards] }
  }
  return { reading: news.reading === undefined ? base.reading : news.reading, parts, lost: false }
}

/** 一个项目的报告：存着的，加上正在写的。 */
export function useReports(id: number) {
  const [state, setState] = useState<ReportState | null>(null)
  const [live, setLive] = useState<Live | null>(null)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    try {
      const s = await api.reports(id)
      setState(s)
      if (!s.running) setLive(null)
      setError('')
    } catch (e) {
      setError(message(e))
    }
  }, [id])

  useEffect(() => { setState(null); setLive(null); void refresh() }, [refresh])

  const running = state?.running ?? false
  useEffect(() => {
    if (!running) return
    setLive(START)
    const source = new EventSource(`/api/projects/${id}/reports/live`)
    source.onmessage = (e) => {
      const news: News = JSON.parse(e.data)
      setLive((old) => merge(old ?? START, news))
      if (news.ended) { source.close(); void refresh() }
    }
    source.onerror = () => {
      // CLOSED：服务说已经写完了，或者登录过期；其余情况浏览器会自己重连
      if (source.readyState === EventSource.CLOSED) void refresh()
      else setLive((old) => old && { ...old, lost: true })
    }
    return () => source.close()
  }, [id, running, refresh])

  /** 返回错误信息，成功返回空。 */
  const run = async (action: () => Promise<unknown>) => {
    try { await action() } catch (e) { return message(e) }
    await refresh()
    return ''
  }
  return {
    state, live, error, refresh,
    generate: (kinds?: Kind[]) => run(() => api.generate(id, kinds)),
    stop: () => run(() => api.stop(id)),
    confirm: (question: string, answer: string) => run(() => api.confirm(id, question, answer)),
  }
}
