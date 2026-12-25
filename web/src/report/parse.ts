/** 把模型写的 Markdown 拆成一节一节：目录、跳转和小票都靠它。纯函数，写到一半的内容也要能拆。 */

export interface Section {
  id: string
  level: 0 | 2 | 3 // 0：第一个标题之前的开场白
  title: string
  body: string
}
export interface Todo { n: number; question: string; where: string }

const TODO = /【待你?确认[：:]\s*([^】]+)】/g
const FENCE = /^\s*(```|~~~)/

/** 还在写的时候，末尾常常停在半截上：半张图、半行表格、没闭合的加粗。先藏起来或补全，免得闪。 */
function trimTail(md: string) {
  const fence = md.lastIndexOf('```mermaid')
  if (fence !== -1 && !md.slice(fence + 3).includes('```')) return `${md.slice(0, fence)}*正在画架构图*`
  const lines = md.split('\n')
  let last = lines.pop()!
  const open = last.lastIndexOf('【')
  if (open !== -1 && !last.includes('】', open)) last = last.slice(0, open)
  if (last.trimStart().startsWith('|')) {
    // 表格至少要有表头和分隔行，浏览器才认得出来
    const row = lines.length > 1 && lines.at(-1)!.trimStart().startsWith('|') && lines.at(-2)!.trimStart().startsWith('|')
    if (!row || !/\|\s*$/.test(last)) last = ''
    if (!row && lines.at(-1)?.trimStart().startsWith('|')) lines.pop()
  }
  last = last.replace(/\*+$/, '')
  if ((last.match(/\*\*/g)?.length ?? 0) % 2) last += '**'
  if ((last.match(/`/g)?.length ?? 0) % 2) last += '`'
  return [...lines, last].join('\n')
}

/** 「1. 全貌」「一、难点」→ 去掉编号；去掉加粗、代码符号，和整句外面的引号。 */
const cleanTitle = (t: string, level: number) => {
  const plain = t.replace(/\*\*|`/g, '').replace(/[：:]\s*$/, '').replace(/([：:]\s*)["“「]([^"“”「」]+)["”」]$/, '$1$2').trim()
  return level === 2 ? plain.replace(/^(\d+[.、]|[一二三四五六七八九十]+、)\s*/, '') : plain
}

export function split(kind: string, markdown: string, writing = false): Section[] {
  // 有的模型会把整篇放进一个 ```markdown 代码块
  let md = markdown.replace(/^\s*```(?:markdown|md)?[ \t]*\n(?=\s*[#>])/, '')
  if (md !== markdown) md = md.replace(/\n```\s*$/, '')
  if (writing) md = trimTail(md)
  const lines = md.split('\n')
  const out: Section[] = [{ id: kind, level: 0, title: '', body: '' }]
  let fenced = false
  lines.forEach((line, i) => {
    if (FENCE.test(line)) fenced = !fenced
    // 小标题有时写成 ###，有时只是整行加粗，都算；最后一行还没写完，先不下结论
    const bold = !fenced && !(writing && i === lines.length - 1) && /^\*\*([^*]+)\*\*\s*[：:]?\s*$/.exec(line)
    const head = fenced ? null : bold ? ['', '###', bold[1]] : /^(#{1,3})\s+(.+)$/.exec(line)
    if (!head) {
      out.at(-1)!.body += line + '\n'
    } else if (head[1].length > 1) { // 一级标题是文档名，页面上另有标题，不重复
      const level = head[1].length as 2 | 3
      out.push({ id: `${kind}-${out.length}`, level, title: cleanTitle(head[2], level), body: '' })
    }
  })
  return out.filter((s) => s.title || s.body.trim())
}

/** 把【待你确认：……】换成链接 #todo-n，由页面画成可以点的标记；同一个问题只算一处。 */
export function collectTodos(docs: Section[][]): { docs: Section[][]; todos: Todo[] } {
  const todos: Todo[] = []
  const marked = docs.map((sections) => sections.map((s) => {
    const head = s.title.split(/[：:]/)[0]
    const where = head.length <= 8 ? head : s.title
    return {
      ...s,
      title: s.title.replace(TODO, '').trim(),
      body: s.body.replace(TODO, (_, raw: string) => {
        const question = raw.replace(/[`*]/g, '').trim()
        const old = todos.find((t) => t.question === question)
        if (old) return `[?](#todo-${old.n}-again)`
        todos.push({ n: todos.length + 1, question, where })
        return `[?](#todo-${todos.length})`
      }),
    }
  }))
  return { docs: marked, todos }
}

/** 图里的文字没加引号、又带了括号时画不出来，补上引号再试一次。 */
export const quoteLabels = (code: string) => code
  .replace(/(\b\w+)\[([^"[\]\n]+)\]/g, '$1["$2"]')
  .replace(/\|([^"|\n]+)\|/g, '|"$1"|')
