import { useEffect, useRef, useState } from 'react'
import { quoteLabels } from './parse'

let engine: Promise<(code: string) => Promise<string>> | undefined
let count = 0

/** 画图的库用到时才下载。颜色走 CSS 变量，切换时段不用重画。 */
const load = () => engine ??= Promise.all([import('@mermaid-js/mermaid-base'), import('@mermaid-js/diagram-flowchart')])
  .then(async ([{ default: mermaid }, { flowchart }]) => {
    await mermaid.registerPlugins([flowchart])
    mermaid.initialize({
      theme: 'base', fontSize: 15, fontFamily: getComputedStyle(document.documentElement).getPropertyValue('--hei'),
      flowchart: { useMaxWidth: false, nodeSpacing: 24, rankSpacing: 38, padding: 10, wrappingWidth: 130 },
    })
    return async (code: string) => {
      const draw = async (c: string) => (await mermaid.render(`diagram-${++count}`, c)).svg
      return draw(code).catch(() => draw(quoteLabels(code)))
    }
  }).catch((e) => { engine = undefined; throw e })

export function Diagram({ code }: { code: string }) {
  const [svg, setSvg] = useState('')
  const [failed, setFailed] = useState(false)
  const zoom = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    let stale = false
    setFailed(false)
    load().then((draw) => draw(code)).then((s) => { if (!stale) setSvg(s) }, (e) => {
      console.warn('架构图没画出来', e)
      if (!stale) setFailed(true)
    })
    return () => { stale = true }
  }, [code])

  if (failed) return <><p className="text-ink2">这张图的写法有问题，画不出来。下面是它的原文，重写一次架构梳理通常就好了。</p><pre>{code}</pre></>
  if (!svg) return <p className="text-ink2">正在画架构图</p>
  const picture = { dangerouslySetInnerHTML: { __html: svg } }
  return (
    <figure className="diagram">
      <div className="fit" {...picture} />
      <button type="button" className="link" onClick={() => zoom.current?.showModal()}>放大看</button>
      {/* 点图以外的地方也能关 */}
      <dialog ref={zoom} aria-label="架构图" onClick={(e) => { if (e.target === e.currentTarget) e.currentTarget.close() }}>
        <button type="button" className="btn" onClick={() => zoom.current?.close()}>关闭</button>
        <div className="full" {...picture} />
      </dialog>
    </figure>
  )
}
