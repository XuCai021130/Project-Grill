import { useEffect, useState } from 'react'

export interface TocItem { id: string; level: 1 | 2 | 3; title: string; note?: string }

export function jump(id: string) {
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
  document.getElementById(id)?.scrollIntoView({ behavior: calm ? 'instant' : 'smooth' })
}

/** 现在读到哪一节：最后一个已经滚到屏幕顶上的标题。 */
function useCurrent(items: TocItem[]) {
  const [current, setCurrent] = useState('')
  const ids = items.map((i) => i.id).join(' ')
  useEffect(() => {
    let frame = 0
    const look = () => {
      frame = 0
      const passed = ids.split(' ').filter((id) => (document.getElementById(id)?.getBoundingClientRect().top ?? Infinity) < 130)
      setCurrent(passed.at(-1) ?? '')
    }
    const later = () => { frame ||= requestAnimationFrame(look) }
    look()
    addEventListener('scroll', later, { passive: true })
    addEventListener('resize', later)
    return () => { cancelAnimationFrame(frame); removeEventListener('scroll', later); removeEventListener('resize', later) }
  }, [ids])
  return current
}

/** 宽屏固定在左边；窄屏收成顶上一条，点开才展开。 */
export function Toc({ items }: { items: TocItem[] }) {
  const current = useCurrent(items)
  const [open, setOpen] = useState(false)
  // 目录比屏幕长时，让当前这一条始终看得见
  useEffect(() => {
    const list = document.querySelector('.toc ol'), item = list?.querySelector('[aria-current]')
    if (!list || !item) return
    const a = list.getBoundingClientRect(), b = item.getBoundingClientRect()
    if (b.top < a.top + 40 || b.bottom > a.bottom - 40) list.scrollTop += b.top - a.top - a.height / 2
  }, [current, open])

  return (
    <nav className="toc" aria-label="目录" data-open={open}>
      <button type="button" className="toc-bar" aria-expanded={open} onClick={() => setOpen(!open)}>
        <b>目录</b><span className="truncate">{items.find((i) => i.id === current)?.title}</span>
      </button>
      <ol>
        {items.map((i) => (
          <li key={i.id} data-level={i.level}>
            <a href={`#${i.id}`} aria-current={i.id === current || undefined}
              onClick={(e) => { e.preventDefault(); setOpen(false); jump(i.id) }}>
              {i.title}{i.note && <small>{i.note}</small>}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  )
}
