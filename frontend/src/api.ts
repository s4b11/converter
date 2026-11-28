export type Category = 'image' | 'document' | 'audio' | 'data'

export interface FormatInfo {
  format: string
  category: Category
  targets: string[]
  mime_type: string
}

export interface FormatsResponse {
  formats: FormatInfo[]
  max_upload_bytes: number
  max_files_per_job: number
}

export type RemoteStatus = 'uploading' | 'queued' | 'processing' | 'done' | 'failed'

export interface ApiErrorBody {
  code: string
  message: string
  details?: { index: number; name: string; code: string; message: string }[]
}

export class ApiError extends Error {
  code: string
  status: number
  details: ApiErrorBody['details']
  constructor(status: number, body: ApiErrorBody) {
    super(body.message)
    this.status = status
    this.code = body.code
    this.details = body.details
  }
}

export interface UploadTarget {
  url: string
  method: 'PUT'
}

export interface CreatedJob {
  job_id: string
  expires_at: number
  files: { id: string; name: string; upload: UploadTarget }[]
}

export interface RemoteFile {
  id: string
  name: string
  source_format: string
  target_format: string
  size: number
  status: RemoteStatus
  error: { code: string; message: string } | null
  output_name: string
  output_size: number | null
  duration_ms: number | null
  download_url: string | null
}

export interface JobView {
  job_id: string
  status: RemoteStatus
  expires_at: number
  summary: Record<string, number>
  files: RemoteFile[]
}

const TOKEN_KEY = 'converter.token'
let onUnauthorized: () => void = () => {}

export const session = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token: string) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
  onUnauthorized: (fn: () => void) => {
    onUnauthorized = fn
  },
  subscribe: (fn: () => void) => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === null || e.key === TOKEN_KEY) fn()
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  },
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const token = session.get()
  if (auth && token) headers.set('Authorization', `Bearer ${token}`)

  let res: Response
  try {
    res = await fetch(path, { ...init, headers })
  } catch {
    throw new ApiError(0, { code: 'NETWORK', message: 'Cannot reach the server. Check your connection.' })
  }
  if (res.status === 204) return undefined as T
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 && auth) onUnauthorized()
    throw new ApiError(res.status, body?.error ?? { code: 'HTTP_ERROR', message: `Request failed (${res.status}).` })
  }
  return body as T
}

export const api = {
  login: (password: string) =>
    request<{ token: string; expires_in: number }>('/api/login', { method: 'POST', body: JSON.stringify({ password }) }, false),
  session: () => request<void>('/api/session'),
  logoutAll: () => request<void>('/api/logout-all', { method: 'POST' }),
  formats: () => request<FormatsResponse>('/api/formats'),
  createJob: (files: { name: string; size: number; target_format: string }[]) =>
    request<CreatedJob>('/api/jobs', { method: 'POST', body: JSON.stringify({ files }) }),
  markUploaded: (jobId: string, fileId: string) =>
    request<unknown>(`/api/jobs/${jobId}/files/${fileId}/uploaded`, { method: 'POST' }),
  start: (jobId: string) => request<unknown>(`/api/jobs/${jobId}/start`, { method: 'POST' }),
  job: (jobId: string) => request<JobView>(`/api/jobs/${jobId}`),
  deleteJob: (jobId: string) => request<void>(`/api/jobs/${jobId}`, { method: 'DELETE' }),
}

/** Streams the file straight to storage (R2 or the local signed endpoint) with progress and cancellation. */
export function uploadFile(
  target: UploadTarget,
  file: File,
  onProgress: (fraction: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(target.method, target.url)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ApiError(xhr.status, { code: 'UPLOAD_FAILED', message: `Upload failed (HTTP ${xhr.status}).` }))
    xhr.onerror = () => reject(new ApiError(0, { code: 'NETWORK', message: 'Upload interrupted. Check your connection.' }))
    xhr.onabort = () => reject(new ApiError(0, { code: 'ABORTED', message: 'Upload cancelled.' }))
    signal.addEventListener('abort', () => xhr.abort(), { once: true })
    xhr.send(file)
  })
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let value = bytes / 1024
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i++
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[i]}`
}

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot < 0 ? '' : name.slice(dot + 1).toLowerCase()
}
