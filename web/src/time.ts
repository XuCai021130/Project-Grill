/** 窗外的时段：默认跟真实时间走，也可以手动定住。整页的颜色跟着 <html data-t> 变。 */
import { useSyncExternalStore } from 'react'

export type Phase = 'day' | 'dusk' | 'night'
export type Mode = 'auto' | Phase
export const MODES: [Mode, string][] = [['auto', '跟随时间'], ['day', '白天'], ['dusk', '黄昏'], ['night', '夜间']]

/** 日落大约冬天 17 点、夏天 19 点；日落前后各 45 分钟算黄昏。 */
export function phaseByClock(d = new Date()): Phase {
  const day = (d.getTime() - new Date(d.getFullYear(), 0, 0).getTime()) / 864e5
  const sunset = 18 + Math.cos(((day - 172) / 365) * 2 * Math.PI)
  const h = d.getHours() + d.getMinutes() / 60
  if (h >= 24 - sunset && h < sunset - 0.75) return 'day'
  return h >= sunset - 0.75 && h < sunset + 0.75 ? 'dusk' : 'night'
}

const KEY = 'grill-time'
const listeners = new Set<() => void>()
let mode: Mode = 'auto'
try {
  const saved = localStorage.getItem(KEY)
  if (MODES.some(([m]) => m === saved)) mode = saved as Mode
} catch { /* 浏览器禁用了存储，就每次都跟随时间 */ }
let phase: Phase = 'day'

function apply() {
  phase = mode === 'auto' ? phaseByClock() : mode
  document.documentElement.dataset.t = phase
  listeners.forEach((f) => f())
}
apply()
setInterval(apply, 30_000)

export const currentPhase = () => phase
export function onTimeChange(f: () => void) {
  listeners.add(f)
  return () => { listeners.delete(f) }
}
export function setMode(m: Mode) {
  mode = m
  try { localStorage.setItem(KEY, m) } catch { /* 同上 */ }
  apply()
}
export const useMode = () => useSyncExternalStore(onTimeChange, () => mode)
