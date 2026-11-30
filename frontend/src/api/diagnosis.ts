/* 智能诊断接口: 会话 / 文件 / DSH 流式对话 */
import { del, get, patch, post, put, TOKEN_KEY } from '@/api/http'

export interface AgentSkill {
  name: string
  description: string
}

export interface AgentStatus {
  enabled: boolean
  ready: boolean
  reason: string
  teamId: number
  teamName: string
  provider: string
  model: string
  modelName: string
  reasoning: string
  apiBase: string
  protocol: string
  hasKey: boolean
  userKey: boolean
  providerConnected: boolean
  keySource: 'user' | 'platform' | ''
  keyHint: string
  permission: string
  models: string[]
  skills: AgentSkill[]
  /* 已部署智能体: 当前使用 + 可选清单 */
  agentId: string
  agentName: string
  agents: AgentOption[]
}

export interface AgentOption {
  id: string
  name: string
  description: string
  builtin: boolean
  available: boolean
}

export interface AgentProvider {
  id: string
  label: string
  defaultBase: string
  protocols: string[]
  requiresBase: boolean
  note: string
  connected: boolean
  source: 'user' | 'platform' | ''
  keyHint: string
  apiBase: string
  protocol: string
  /* 该供应商下最后一次的模型选择 */
  model: string
  modelName: string
  reasoning: string
}

export interface AgentModelOption {
  id: string
  name: string
}

export interface AgentReasoningOption {
  id: string
  name: string
}

export interface AgentReasoningResult {
  levels: AgentReasoningOption[]
  default: string
}

/** 模型选择 (连接凭据按供应商单独保存) */
export interface AgentConfigPayload {
  provider: string
  model: string
  model_name?: string
  reasoning?: string
}

export interface ProviderConnectionPayload {
  api_key?: string
  api_base: string
  protocol: string
}

export interface ModelQueryPayload {
  provider: string
  api_key?: string
  api_base: string
  protocol: string
}

export interface AgentConfigTestResult {
  ok: boolean
  message: string
  models?: AgentModelOption[]
}

export interface SessionInfo {
  id: string
  title: string
  model: string
  teamId: number | null
  provider: string
  modelName: string
  reasoning: string
  selectedKbIds: number[]
  kbTopK: number
  /* 会话绑定的本地目录 (文件栏), 空=未选择 */
  localRoot: string
  /* 本机导入的会话工作区根 (文件栏「本机导入」面板), 空=还没导入过 */
  clientRoot: string
  /* 会话勾选的文件 (文件栏), 切回会话时恢复 */
  selectedFiles: Array<{ id: string; name: string; path: string; size?: string }>
  userId: number
  ownerName: string
  teamName: string
  canManage: boolean
  messageCount: number
  createdAt: string
  updatedAt: string
}

export interface KbCitation {
  index: number
  chunkId: number
  documentId: number
  kbId: number
  kbName: string
  title: string
  content: string
  score: number
}

/** 团队可用模型 (按团队分组) */
export interface CatalogModel {
  rowId: number
  modelId: string
  name: string
  provider: string
  providerLabel: string
  isDefault: boolean
}

export interface CatalogTeam {
  id: number
  name: string
  selection: { modelRowId: number; reasoning: string } | null
  models: CatalogModel[]
}

export interface CatalogResult {
  teams: CatalogTeam[]
}

export type ToolBlock = {
  kind: 'tool'
  id: string
  name: string
  title: string
  toolKind?: string
  status: 'running' | 'done' | 'failed'
  input: string
  output: string
}

export type KbBlock = {
  kind: 'kb'
  citations: KbCitation[]
  queries?: string[]
  note?: string
}

export type ArtifactBlock = {
  kind: 'artifact'
  name: string
  path: string
  size: number
}

export type MessageBlock =
  | { kind: 'text'; text: string }
  | { kind: 'thought'; text: string }
  | { kind: 'file'; name: string; taskId?: string }
  | ToolBlock
  | KbBlock
  | ArtifactBlock

export interface ChatMessage {
  id: number | string
  role: 'user' | 'assistant'
  blocks: MessageBlock[]
  usage?: Record<string, unknown>
  error?: string
  createdAt?: string
}

export interface FileNode {
  id: string
  name: string
  meta?: string
  kind: 'dir' | 'file'
  path?: string
  size?: number
  children?: FileNode[]
}

export interface FileContent {
  kind: 'text' | 'image' | 'notice'
  content: string
  lang?: string
  size?: number
  truncated?: boolean
}

export interface FileRef {
  taskId?: string
  path?: string
  name: string
}

/* ---------- 基础 ---------- */
export const agentStatus = (teamId?: number) =>
  get<AgentStatus>('/diagnosis/status', teamId ? { team_id: teamId } : undefined)
export const fetchCatalog = () => get<CatalogResult>('/diagnosis/catalog')
export const saveTeamSelection = (body: { team_id: number; model_row_id: number; reasoning?: string; agent_id?: string }) =>
  put<AgentStatus>('/diagnosis/selection', body)
export const listAgents = () => get<{ agents: AgentOption[] }>('/diagnosis/agents')
export const createAgent = (body: { name: string; description?: string }) =>
  post<AgentOption>('/diagnosis/agents', body)
export const listProviders = () => get<AgentProvider[]>('/diagnosis/providers')
export const saveProviderConnection = (provider: string, body: ProviderConnectionPayload) =>
  put<AgentProvider>(`/diagnosis/providers/${provider}`, body)
export const deleteProviderConnection = (provider: string) =>
  del<AgentProvider>(`/diagnosis/providers/${provider}`)
export const saveAgentConfig = (body: AgentConfigPayload) =>
  put<AgentStatus>('/diagnosis/config', body)
export const fetchAgentModels = (body: ModelQueryPayload) =>
  post<AgentConfigTestResult>('/diagnosis/config/models', body)
export const fetchAgentReasoning = (body: { provider: string; model: string }) =>
  post<AgentReasoningResult>('/diagnosis/config/reasoning', body)
export const listSessions = (teamId?: number, offset = 0) =>
  get<SessionInfo[]>('/diagnosis/sessions', { team_id: teamId, offset })
export const createSession = (title = '', teamId?: number) =>
  post<SessionInfo>('/diagnosis/sessions', { title, team_id: teamId })
export const renameSession = (id: string, title: string) =>
  patch<SessionInfo>(`/diagnosis/sessions/${id}`, { title })
export const patchSession = (id: string, body: {
  title?: string
  selectedKbIds?: number[]
  kbTopK?: number
  localRoot?: string
  selectedFiles?: Array<{ id: string; name: string; path: string; size?: string }>
}) => {
  const payload: Record<string, unknown> = {}
  if (body.title !== undefined) payload.title = body.title
  if (body.selectedKbIds !== undefined) payload.selected_kb_ids = body.selectedKbIds
  if (body.kbTopK !== undefined) payload.kb_top_k = body.kbTopK
  if (body.localRoot !== undefined) payload.local_root = body.localRoot
  if (body.selectedFiles !== undefined) payload.selected_files = body.selectedFiles
  return patch<SessionInfo>(`/diagnosis/sessions/${id}`, payload)
}
export const deleteSession = (id: string) => del(`/diagnosis/sessions/${id}`)
/* 批量删除: 只删自己的会话, 返回实际删除数 */
export const batchDeleteSessions = (ids: string[]) =>
  post<{ deleted: number }>('/diagnosis/sessions/batch-delete', { ids })

export interface ClientUploadResult {
  root: string
  /* 用户共享本机导入目录根(local/<用户 id>): 多次导入共用, 前端以它为树根实现追加 */
  workspace: string
  files: number
  /* 同路径且内容一致(sha256 比对)已存在而跳过的数量 */
  skipped: number
  size: number
}

/** 用户共享本机导入目录根: 文件树一次性绑定, 切换会话不再重载 */
export const localRoot = () => get<{ root: string; exists: boolean }>('/diagnosis/local-root')

/** 把浏览器所选本机目录/文件分批追加到用户共享本机导入目录, 返回目录根路径 */
export async function uploadClientDir(
  items: Array<{ file: File; path: string }>,
  meta: { rootName: string; force?: boolean; teamId?: number },
): Promise<ClientUploadResult> {
  const form = new FormData()
  for (const it of items) {
    form.append('files', it.file, it.file.name)
    form.append('paths', it.path)
  }
  form.append('root_name', meta.rootName)
  if (meta.force) form.append('force', 'true')
  if (meta.teamId) form.append('team_id', String(meta.teamId))
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const resp = await fetch(`/api/diagnosis/local/uploads`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  })
  if (!resp.ok) {
    let detail = `导入失败 (${resp.status})`
    try {
      const body = await resp.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      /* 非 JSON 响应, 保留默认提示 */
    }
    throw new Error(detail)
  }
  return (await resp.json()) as ClientUploadResult
}

export const listMessages = (id: string) => get<ChatMessage[]>(`/diagnosis/sessions/${id}/messages`)
/* 删除会话内单条消息 */
export const deleteMessage = (sessionId: string, messageId: number) =>
  del(`/diagnosis/sessions/${sessionId}/messages/${messageId}`)
export const listFiles = () => get<FileNode[]>('/diagnosis/files')
export const readFile = (fileId: string) =>
  get<FileContent>('/diagnosis/files/content', { file_id: fileId })

export interface ReportArtifact {
  name: string
  size: number
}

export interface ToolTraceStep {
  kind: 'thought' | 'tool'
  name: string
  status: string
  text: string
}

export interface ToolTrace {
  callId: string
  name: string
  title: string
  status: 'running' | 'done' | 'failed'
  input: string
  output: string
  steps: ToolTraceStep[]
}

export const listArtifacts = (sessionId: string) =>
  get<ReportArtifact[]>(`/diagnosis/sessions/${sessionId}/artifacts`)

export const readArtifact = (sessionId: string, path: string) =>
  get<{ name: string; kind: 'html' | 'json'; size: number; content: string }>(
    `/diagnosis/sessions/${sessionId}/artifacts/${path}`,
  )

export const fetchToolTrace = (sessionId: string, callId: string) =>
  get<ToolTrace>(`/diagnosis/sessions/${sessionId}/tool-trace`, { callId })

export async function downloadArtifact(sessionId: string, path: string) {
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const resp = await fetch(`/api/diagnosis/sessions/${sessionId}/artifacts/${path}?download=1`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!resp.ok) throw new Error('下载失败')
  const blob = await resp.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  const name = path.split('/').pop() || 'report'
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

/* ---------- 流式发送 ---------- */
export interface StreamHandlers {
  onEvent: (event: string, data: any) => void
}

/** POST 流式读取 (SSE), 返回后本次对话结束 */
export async function sendMessage(
  sessionId: string,
  text: string,
  files: FileRef[],
  handlers: StreamHandlers,
  signal?: AbortSignal,
  selection?: { modelRowId?: number; reasoning?: string },
): Promise<void> {
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const resp = await fetch(`/api/diagnosis/sessions/${sessionId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      text,
      files: files.map((f) => (f.taskId
        ? { task_id: f.taskId, name: f.name }
        : { path: f.path ?? '', name: f.name })),
      model_row_id: selection?.modelRowId,
      reasoning: selection?.reasoning || '',
    }),
    signal,
  })

  if (!resp.ok || !resp.body) {
    let detail = `请求失败 (${resp.status})`
    try {
      const body = await resp.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  const dispatch = (raw: string) => {
    const lines = raw.split('\n')
    let event = 'message'
    const data: string[] = []
    for (const line of lines) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
    }
    if (!data.length) return
    const payload = data.join('\n')
    if (!payload) return
    try {
      handlers.onEvent(event, JSON.parse(payload))
    } catch {
      handlers.onEvent(event, payload)
    }
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let index = buffer.indexOf('\n\n')
    while (index >= 0) {
      dispatch(buffer.slice(0, index))
      buffer = buffer.slice(index + 2)
      index = buffer.indexOf('\n\n')
    }
  }
  if (buffer.trim()) dispatch(buffer)
}
