import { createContext, isValidElement, memo, type ReactNode, useContext } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Diagram } from './Diagram'
import type { Todo } from './parse'

/** 正文里的标记要知道问题是什么、答了没有；放在 context 里，补答案时不用重画整篇。 */
export const Todos = createContext<{ todos: Todo[]; answers: Map<string, string>; open: (question: string) => void }>(
  { todos: [], answers: new Map(), open: () => {} })

function TodoMark({ href }: { href: string }) {
  const { todos, answers, open } = useContext(Todos)
  const [, n, again] = /^#todo-(\d+)(-again)?$/.exec(href) ?? []
  const todo = todos.find((t) => t.n === Number(n))
  if (!todo) return null
  const answer = answers.get(todo.question)
  return (
    <button type="button" id={again ? undefined : `todo-${n}`} className={answer ? 'todo done' : 'todo'} onClick={() => open(todo.question)}>
      {answer ? <>你补的：{answer}</> : <>待确认 {n}：{todo.question}</>}
    </button>
  )
}

const components: Components = {
  a: ({ href = '', children }) => href.startsWith('#todo-') ? <TodoMark href={href} />
    : <a href={href} target="_blank" rel="noreferrer">{children}</a>,
  table: ({ children }) => <div className="table-box"><table>{children}</table></div>,
  img: () => null, // 报告里不该有图片，也不去加载外面的地址
  pre: ({ children }) => {
    const code = isValidElement<{ className?: string; children?: ReactNode }>(children) ? children.props : {}
    return code.className?.includes('language-mermaid') ? <Diagram code={String(code.children)} /> : <pre>{children}</pre>
  },
}

export const Markdown = memo(({ text }: { text: string }) =>
  <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{text}</ReactMarkdown>)
