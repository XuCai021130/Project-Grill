import { type FormEvent, useEffect, useRef, useState } from 'react'
import { ErrorText } from '../ui'
import type { Todo } from './parse'
import { jump } from './Toc'

interface Props {
  name: string
  todos: Todo[]
  answers: Map<string, string>
  editing: string | null // 正在填哪一条，存的是问题原文
  setEditing: (question: string | null) => void
  confirm: (question: string, answer: string) => Promise<string>
  canRewrite: boolean // 有答案还没写进报告
  rewrite: () => void
  busy: boolean
}

/** 待确认小票：报告里标了【待你确认】的地方，一条一条补上。 */
export function Receipt({ name, todos, answers, editing, setEditing, confirm, canRewrite, rewrite, busy }: Props) {
  const left = todos.filter((t) => !answers.has(t.question)).length
  // 以前补过、现在的报告里已经不再问的
  const earlier = [...answers.keys()].filter((q) => !todos.some((t) => t.question === q))
  const row = (question: string, no: string, todo?: Todo) => (
    <Row key={question} no={no} question={question} todo={todo} answer={answers.get(question)}
      open={editing === question} setOpen={(v) => setEditing(v ? question : null)} confirm={confirm} />
  )
  return (
    <aside className="receipt" id="receipt" aria-label="待确认小票">
      <div className="slip">
        <h2>待确认小票</h2>
        <p className="receipt-name">{name}</p>
        {todos.length > 0 && (
          <>
            <p className="receipt-hint">报告里缺的，面试官可能会问。<br />点问题看原文。</p>
            <ol>{todos.map((t) => row(t.question, String(t.n), t))}</ol>
            <p className="receipt-sum"><span>还差</span><b>{left}</b></p>
          </>
        )}
        {canRewrite && (
          <div className="mb-3">
            <button type="button" className="btn main w-full" disabled={busy} onClick={rewrite}>{busy ? '正在写' : '把补上的写进报告'}</button>
            <p className="receipt-hint mt-2">只重写前两份，八股不动。</p>
          </div>
        )}
        {earlier.length > 0 && <><h3>之前补的</h3><ol>{earlier.map((q) => row(q, '·'))}</ol></>}
      </div>
    </aside>
  )
}

function Row({ no, question, todo, answer, open, setOpen, confirm }: {
  no: string; question: string; todo?: Todo; answer?: string; open: boolean
  setOpen: (v: boolean) => void; confirm: Props['confirm']
}) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (!open) return
    setText(answer ?? '')
    setError('')
    box.current?.focus({ preventScroll: true })
    box.current?.closest('li')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [open]) // eslint-disable-line -- 只在打开的那一下填入旧答案，不然会冲掉正在写的

  async function save(value: string) {
    setSaving(true)
    const failed = await confirm(question, value.trim())
    setSaving(false)
    setError(failed)
    if (!failed) setOpen(false)
  }
  return (
    <li>
      <span className="no">{no}</span>
      {todo ? <button type="button" className="ask" title={`在「${todo.where}」`} onClick={() => jump(`todo-${todo.n}`)}>{question}</button> : <p>{question}</p>}
      {!open && <button type="button" className="link" aria-label={`${answer ? '修改' : '补上'}：${question}`} onClick={() => setOpen(true)}>{answer ? '修改' : '补上'}</button>}
      <div className="more">
        {open ? (
          <form onSubmit={(e: FormEvent) => { e.preventDefault(); void save(text) }}>
            <textarea ref={box} className="input" rows={3} maxLength={1000} aria-label={question} value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') setOpen(false)
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void save(text)
              }} />
            <ErrorText>{error}</ErrorText>
            <div className="acts">
              <button className="link" disabled={saving || (!text.trim() && !answer)}>{text.trim() || !answer ? '保存' : '清掉'}</button>
              <button type="button" className="link" disabled={saving} onClick={() => save('没做过')}>没做过</button>
              <button type="button" className="link" disabled={saving} onClick={() => setOpen(false)}>取消</button>
            </div>
          </form>
        ) : answer && <p className="answer">{answer}</p>}
      </div>
    </li>
  )
}
