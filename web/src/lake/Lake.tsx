import { useEffect, useLayoutEffect, useRef } from 'react'
import { MODES, setMode, useMode } from '../time'
import chair from './chair.svg?raw'
import cup from './cup.svg?raw'
import lamp from './lamp.svg?raw'
import { createLake, type LakeHandle } from './render'

export function Lake() {
  const canvas = useRef<HTMLCanvasElement>(null)
  const lake = useRef<LakeHandle>(null)
  useEffect(() => {
    lake.current = createLake(canvas.current!)
    document.fonts.ready.then(() => lake.current?.measure())
    return () => { lake.current?.dispose(); lake.current = null }
  }, [])
  // 换页面之后，窗景的大小和桌沿的位置都变了
  useLayoutEffect(() => lake.current?.measure())
  return <canvas id="lake" ref={canvas} aria-hidden="true" />
}

const svg = (html: string) => ({ dangerouslySetInnerHTML: { __html: html } })
export const Cup = () => <div className="cup" data-lake="cup" aria-hidden="true" {...svg(cup)} />
export const Chair = () => <div className="chair" aria-hidden="true" {...svg(chair)} />
export const Lamp = () => (
  <div className="lamp" data-lake="lamp" aria-hidden="true">
    <div className="halo" />
    <div {...svg(lamp)} />
  </div>
)
export const Frames = () => (
  <>
    <i className="frame f1" data-lake="f1" />
    <i className="frame f2" data-lake="f2" />
    <i className="frame top" />
  </>
)

export function TimeSwitch() {
  const mode = useMode()
  return (
    <div className="time" role="group" aria-label="窗外的时段">
      {MODES.map(([m, name]) => (
        <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}>{name}</button>
      ))}
    </div>
  )
}
