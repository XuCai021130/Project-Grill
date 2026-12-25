/** 用 WebGL 画湖。整个应用只有一块画布，切换页面时只重新量尺寸，太阳和水波不会跳。 */
import { currentPhase, onTimeChange } from '../time'
import fragment from './lake.frag?raw'

const PHASE = { day: 0, dusk: 1, night: 2 }
const FRAME_MS = 31 // 水面动得慢，每秒 30 帧足够
const READING = { frame: 48, speed: 0.45, wave: 0.6 } // 湖景垫在报告后面时：慢一点、轻一点，也省电
const UNIFORMS = ['R', 'P', 'T', 'S', 'E', 'K', 'F', 'V', 'H'] as const
type Uniforms = Record<(typeof UNIFORMS)[number], WebGLUniformLocation | null>
type Layout = { P: number; E: number; K: number[]; F: number[]; V: number; H: number; reading: boolean }

export interface LakeHandle { measure: () => void; dispose: () => void }

function setup(gl: WebGLRenderingContext): Uniforms {
  const compile = (type: number, source: string) => {
    const s = gl.createShader(type)!
    gl.shaderSource(s, source)
    gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s) ?? '')
    return s
  }
  const p = gl.createProgram()!
  gl.attachShader(p, compile(gl.VERTEX_SHADER, 'attribute vec2 a;void main(){gl_Position=vec4(a,0,1);}'))
  gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fragment))
  gl.bindAttribLocation(p, 0, 'a')
  gl.linkProgram(p)
  gl.useProgram(p)
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
  gl.enableVertexAttribArray(0)
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0)
  // 随机数表：云、水波、木纹都从这里取，比在显卡里现算快四倍
  const noise = new Uint8Array(256 * 256)
  let seed = 20251225
  for (let i = 0; i < noise.length; i++) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    noise[i] = seed >>> 24
  }
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture())
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, 256, 256, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, noise)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
  return Object.fromEntries(UNIFORMS.map((n) => [n, gl.getUniformLocation(p, n)])) as Uniforms
}

const ease = (x: number) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2)

export function createLake(canvas: HTMLCanvasElement): LakeHandle {
  const root = document.documentElement
  const gl = canvas.getContext('webgl', { alpha: false, antialias: false, powerPreference: 'low-power' })
  if (!gl) {
    root.classList.add('flat')
    return { measure() {}, dispose() {} }
  }
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
  let U = setup(gl)
  let layout: Layout | null = null
  let scale = 1
  // 时段：从 from 走到 to，途中经过黄昏
  let S = PHASE[currentPhase()], from = S, to = S, started = -Infinity

  // 水的时间自己累计，换页面改快慢时水波才不会跳
  let clock = 0, drawn = performance.now()

  const draw = (now: number) => {
    if (!layout || gl.isContextLost()) return
    clock += Math.min(100, Math.max(0, now - drawn)) * (layout.reading ? READING.speed : 1)
    drawn = now
    const k = Math.min(1, (now - started) / (1500 * Math.max(1, Math.abs(to - from)) + 900))
    S = from + (to - from) * ease(k)
    const { P, E, K, F, V, H, reading } = layout
    gl.uniform2f(U.R, canvas.width / P, canvas.height / P)
    gl.uniform1f(U.P, P)
    gl.uniform1f(U.T, (clock / 1000) % 3600)
    gl.uniform1f(U.S, S)
    gl.uniform1f(U.E, E)
    gl.uniform4f(U.K, K[0], K[1], K[2], K[3])
    gl.uniform2f(U.F, F[0], F[1])
    gl.uniform1f(U.V, V)
    gl.uniform2f(U.H, H, reading ? READING.wave : 1)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
  }

  const watched = new Set<Element>()
  const observer = new ResizeObserver(() => measure())

  /** 从页面上量出：窗景多高、桌沿和水平线在哪、灯和杯子在哪。没有桌沿就整块都是湖。 */
  function measure() {
    const area = document.querySelector('[data-lake=area]')
    const edge = area?.querySelector('[data-lake=edge]')
    canvas.style.visibility = area ? '' : 'hidden'
    if (!area) { layout = null; return }
    for (const el of watched) if (el !== area && el !== edge) { observer.unobserve(el); watched.delete(el) }
    for (const el of [area, edge]) if (el && !watched.has(el)) { watched.add(el); observer.observe(el) }

    const box = area.getBoundingClientRect()
    const at = (name: string) => {
      const r = area.querySelector(`[data-lake=${name}]`)?.getBoundingClientRect()
      return r?.width ? { x: r.left + r.width / 2 - box.left, y: r.top - box.top, w: r.width, h: r.height } : null
    }
    const P = Math.min(devicePixelRatio || 1, 1.5) * scale
    const cup = at('cup'), lamp = at('lamp'), f1 = at('f1'), f2 = at('f2')
    const E = edge ? edge.getBoundingClientRect().top - box.top : box.height
    const horizon = area.querySelector('[data-lake=horizon]')?.getBoundingClientRect()
    layout = {
      P, E, V: at('title') ? 1 : 0, H: horizon ? (horizon.top - box.top) / E : 0.655, reading: !!horizon,
      K: [cup ? cup.x - cup.w * 0.06 : -1, cup ? cup.y + cup.h * 0.27 : 0, lamp?.x ?? box.width / 2, lamp ? lamp.y + lamp.h * 0.92 : 0],
      F: [f1?.x ?? -999, f2?.x ?? -999],
    }
    const w = Math.round(box.width * P), h = Math.round(box.height * P)
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
      canvas.style.width = `${box.width}px`
      canvas.style.height = `${box.height}px`
      gl!.viewport(0, 0, w, h)
    }
    draw(performance.now())
  }

  /** 打开时先画几帧测速，集成显卡自动降一点清晰度。 */
  function calibrate() {
    const px = new Uint8Array(4)
    const run = (n: number) => {
      const start = performance.now()
      for (let i = 0; i < n; i++) { draw(performance.now()); gl!.readPixels(0, 0, 1, 1, gl!.RGBA, gl!.UNSIGNED_BYTE, px) }
      return (performance.now() - start) / n
    }
    run(1)
    const ms = run(3)
    if (ms > 14) { scale = Math.max(0.7, Math.sqrt(14 / ms)); measure() }
  }

  let frame = 0, last = 0, prev = 0, seen = 0, slow = 0
  const loop = (now: number) => {
    frame = requestAnimationFrame(loop)
    const gap = now - prev
    prev = now
    if (!layout || (!layout.reading && scrollY > canvas.offsetHeight)) { seen = slow = 0; return } // 滚过去看不见了，就不画
    if (gap < 400) { // 还是跟不上，再降一档
      seen++
      if (gap > 30) slow++
      if (seen >= 60) {
        if (slow > 40 && scale > 0.5) { scale *= 0.75; measure() }
        seen = slow = 0
      }
    }
    if (now - last < (layout.reading ? READING.frame : FRAME_MS)) return
    last = now
    draw(now)
  }

  const stopTime = onTimeChange(() => {
    const next = PHASE[currentPhase()]
    if (next === to) return
    from = S
    to = next
    started = calm ? -Infinity : performance.now()
    if (calm) draw(performance.now())
  })
  // 电脑睡眠唤醒后显卡可能会丢掉画面，恢复时重新准备一次
  const lost = (e: Event) => { e.preventDefault(); root.classList.add('flat') }
  const restored = () => { U = setup(gl); root.classList.remove('flat'); gl.viewport(0, 0, canvas.width, canvas.height); measure() }
  canvas.addEventListener('webglcontextlost', lost)
  canvas.addEventListener('webglcontextrestored', restored)

  measure()
  if (layout) calibrate()
  if (!calm) frame = requestAnimationFrame(loop)
  return {
    measure,
    dispose() {
      cancelAnimationFrame(frame)
      observer.disconnect()
      stopTime()
      canvas.removeEventListener('webglcontextlost', lost)
      canvas.removeEventListener('webglcontextrestored', restored)
    },
  }
}
