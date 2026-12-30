// 检索支持布尔运算：AND / OR / NOT（不区分大小写）、括号分组、引号精确短语，相邻词默认为 AND
type SearchNode =
  | { op: 'and' | 'or'; left: SearchNode; right: SearchNode }
  | { op: 'not'; node: SearchNode }
  | { term: string }

function searchTokens(input: string): string[] {
  const tokens: string[] = []
  let current = ''
  let quoted = false
  const flush = () => {
    if (!current) return
    tokens.push(quoted ? `\u0000${current}` : current)
    current = ''
    quoted = false
  }
  for (const ch of input.normalize('NFKC')) {
    if (ch === '"' || ch === '“' || ch === '”') {
      if (quoted) flush()
      else { flush(); quoted = true }
    } else if (!quoted && (/\s/.test(ch) || ch === '(' || ch === ')' || ch === '（' || ch === '）')) {
      flush()
      if (ch === '(' || ch === '（') tokens.push('(')
      if (ch === ')' || ch === '）') tokens.push(')')
    } else current += ch
  }
  flush()
  return tokens
}

function parseSearch(tokens: string[]): SearchNode | null {
  let pos = 0
  const peek = () => tokens[pos]
  const keyword = (value: string) =>
    peek() !== undefined && !peek().startsWith('\u0000') && peek().toUpperCase() === value
  function parseOr(): SearchNode | null {
    let node = parseAnd()
    while (node && keyword('OR')) {
      pos += 1
      const right = parseAnd()
      if (!right) return null
      node = { op: 'or', left: node, right }
    }
    return node
  }
  function parseAnd(): SearchNode | null {
    let node = parseNot()
    while (node && peek() !== undefined && peek() !== ')' && !keyword('OR')) {
      if (keyword('AND')) { pos += 1; continue }
      const right = parseNot()
      if (!right) return null
      node = { op: 'and', left: node, right }
    }
    return node
  }
  function parseNot(): SearchNode | null {
    if (keyword('NOT')) {
      pos += 1
      const node = parseNot()
      return node && { op: 'not', node }
    }
    if (peek() === '(') {
      pos += 1
      const node = parseOr()
      if (!node || peek() !== ')') return null
      pos += 1
      return node
    }
    const token = tokens[pos]
    if (token === undefined || token === ')' || token === '(' || keyword('AND') || keyword('OR')) return null
    pos += 1
    const term = token.startsWith('\u0000') ? token.slice(1) : token
    return { term: normalizeSearch(term) }
  }
  const node = parseOr()
  return node && pos === tokens.length ? node : null
}

export function normalizeSearch(text: string): string {
  return text.normalize('NFKC').replace(/\s/g, '').replace(/[—–]/g, '-').toUpperCase()
}

// 返回匹配函数，入参为已归一化的各字段文本；空检索返回 null，语法错误退化为整串模糊匹配
export function compileSearch(query: string): ((cells: string[]) => boolean) | null {
  const trimmed = query.trim()
  if (!trimmed) return null
  const tokens = searchTokens(trimmed)
  if (!tokens.length) return null
  const parsed = parseSearch(tokens)
  const node: SearchNode = parsed ?? { term: normalizeSearch(trimmed) }
  const test = (current: SearchNode, cells: string[]): boolean => {
    if ('term' in current) return cells.some(cell => cell.includes(current.term))
    if (current.op === 'not') return !test(current.node, cells)
    if (current.op === 'and') return test(current.left, cells) && test(current.right, cells)
    return test(current.left, cells) || test(current.right, cells)
  }
  return cells => test(node, cells)
}

export const searchCells = (...values: (string | number | null | undefined)[]) =>
  values.map(value => normalizeSearch(value == null ? '' : String(value)))
