/* 助手回复中的文件引用 → 可点击链接
   只有「能唯一对应到左侧文件树里某个真实文件」的路径才链接化, 其余文本原样保留.
   链接用行内锚点 #diag-<序号>, 序号指向本次渲染的 targets 数组, 由 MarkdownView 回传. */
import type { FileNode } from '@/api/diagnosis'

export interface FileLinkTarget {
  /** 团队日志: 节点 id; 本机导入: 绝对路径 */
  id: string
  name: string
  path: string
  source: 'log' | 'local'
}

export interface LinkifyResult {
  text: string
  /** 本次渲染里被链接化的目标, 下标与 #diag-<序号> 对应 */
  targets: FileLinkTarget[]
}

const EXT =
  'log|txt|json|jsonl|csv|conf|ini|yaml|yml|xml|out|err|sar|dmesg|md|stack|trace|dump|' +
  'tgz|tar|gz|zip|xz|bz2|7z|png|jpg|jpeg|gif|webp|svg|bmp'

/* 单次扫描: 要么命中行内代码, 要么命中裸路径; 行内代码优先(同一起点时先匹配反引号) */
const SCAN_RE = new RegExp(
  '`([^`\\n]+)`' +
    '|' +
    `(?:[A-Za-z0-9_.\\-\\u4e00-\\u9fa5]+[\\\\/])*[A-Za-z0-9_.\\-\\u4e00-\\u9fa5]+\\.(?:${EXT})(?::\\d+)?`,
  'gi',
)
/* 围栏代码块整体跳过: 里面是日志原文, 不能改写成链接 */
const FENCE_RE = /(```[\s\S]*?```|~~~[\s\S]*?~~~)/

/* 索引路径的最后 N 段: 模型常写相对路径(uploads/xxx/a.log), 磁盘上是绝对路径 */
const SUFFIX_MAX = 5

const norm = (p: string) => p.replace(/\\/g, '/').replace(/^\.?\/+/, '').toLowerCase()
const segsOf = (p: string) => norm(p).split('/').filter(Boolean)
/* 去掉引用里的行号后缀(:123) */
const stem = (t: string) => t.replace(/:\d+$/, '')

function buildIndex(targets: FileLinkTarget[]): Map<string, FileLinkTarget | null> {
  const map = new Map<string, FileLinkTarget | null>()
  for (const t of targets) {
    const segs = segsOf(t.path)
    if (!segs.length) continue
    const max = Math.min(SUFFIX_MAX, segs.length)
    for (let n = 1; n <= max; n++) {
      const key = segs.slice(-n).join('/')
      const prev = map.get(key)
      /* 同名不同文件: 记为歧义(null), 宁可不错链 */
      if (prev === undefined) map.set(key, t)
      else if (prev && prev.id !== t.id) map.set(key, null)
    }
  }
  return map
}

/* 优先最长后缀; 一旦命中歧义就放弃(更短的只会更歧义) */
function lookup(index: Map<string, FileLinkTarget | null>, token: string): FileLinkTarget | null {
  const segs = segsOf(stem(token))
  if (!segs.length) return null
  const max = Math.min(SUFFIX_MAX, segs.length)
  for (let n = max; n >= 1; n--) {
    const hit = index.get(segs.slice(-n).join('/'))
    if (hit === undefined) continue
    return hit
  }
  return null
}

/* 已处于 markdown 链接里(标签或目标)时不再改写, 避免产生嵌套链接 */
function insideMarkdownLink(text: string, pos: number): boolean {
  const prev = text[pos - 1]
  if (prev === '[') return true
  const open = text.lastIndexOf('](', pos)
  if (open < 0) return false
  const close = text.lastIndexOf(')', pos)
  return open > close
}

const indexCache = new WeakMap<FileLinkTarget[], Map<string, FileLinkTarget | null>>()

function indexOf(targets: FileLinkTarget[]) {
  let index = indexCache.get(targets)
  if (!index) {
    index = buildIndex(targets)
    indexCache.set(targets, index)
  }
  return index
}

function linkSegment(seg: string, index: Map<string, FileLinkTarget | null>, out: FileLinkTarget[]): string {
  const href = (t: FileLinkTarget) => `#diag-${out.push(t) - 1}`
  let res = ''
  let last = 0
  SCAN_RE.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = SCAN_RE.exec(seg))) {
    const whole = m[0]
    const code = m[1]
    const start = m.index
    if (insideMarkdownLink(seg, start)) continue
    if (code !== undefined) {
      const hit = lookup(index, code)
      res += seg.slice(last, start)
      /* 行内代码整体包进链接: 反引号必须留在链接文字里, 否则渲染成字面量 */
      res += hit ? `[\`${code}\`](${href(hit)})` : whole
    } else {
      const hit = lookup(index, whole)
      res += seg.slice(last, start)
      res += hit ? `[${whole}](${href(hit)})` : whole
    }
    last = start + whole.length
  }
  return res + seg.slice(last)
}

/** 把文本里能对应到已知文件的路径转成 #diag-<序号> 链接 */
export function linkifyFiles(text: string, targets: FileLinkTarget[]): LinkifyResult {
  const out: FileLinkTarget[] = []
  if (!text || !targets.length) return { text, targets: out }
  const index = indexOf(targets)
  const parts = text.split(FENCE_RE)
  const linked = parts.map((p, i) => (i % 2 === 1 ? p : linkSegment(p, index, out))).join('')
  return { text: linked, targets: out }
}

/** 团队日志树 → 链接目标(路径为树内相对路径, 与模型引用的写法基本一致) */
export function collectLogFiles(nodes: FileNode[]): FileLinkTarget[] {
  const out: FileLinkTarget[] = []
  const walk = (list: FileNode[], prefix: string) => {
    for (const n of list) {
      const path = prefix ? `${prefix}/${n.name}` : n.name
      if (n.kind === 'file') out.push({ id: n.id, name: n.name, path, source: 'log' })
      else walk(n.children ?? [], path)
    }
  }
  walk(nodes, '')
  return out
}

/** 本机工作区的全部文件路径 → 链接目标 */
export function collectLocalFiles(paths: string[]): FileLinkTarget[] {
  return paths.map((path) => ({
    id: path,
    name: path.split(/[\\/]/).pop() || path,
    path,
    source: 'local' as const,
  }))
}
