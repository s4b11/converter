import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AudioLines,
  Braces,
  CircleCheck,
  CircleX,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ChevronsUpDown,
  ArrowDown,
  ArrowUp,
  Download,
  FileText,
  Files,
  Filter,
  Image as ImageIcon,
  LoaderCircle,
  LogOut,
  MonitorOff,
  Search,
  Trash2,
  Upload,
  X,
  type LucideIcon,
} from 'lucide-react'
import {
  api,
  ApiError,
  extensionOf,
  formatBytes,
  session,
  uploadFile,
  type Category,
  type FormatsResponse,
  type RemoteFile,
} from './api'
import Login from './Login'
import { Dropdown, type MenuItem } from './ui/Dropdown'
import { ConfirmDialog } from './ui/ConfirmDialog'
import { BrandMark, Icon } from './ui/icons'
import { ThemeToggle } from './ui/theme'
import { ToastHost, showMessage } from './ui/Toast'
import { TooltipLayer } from './ui/Tooltip'

type Phase = 'ready' | 'uploading' | 'processing' | 'done' | 'failed'
type SortKey = 'name' | 'size' | 'status'
type Dir = 'asc' | 'desc'

interface Item {
  key: string
  file: File
  category: Category | null
  targets: string[]
  target: string
  phase: Phase
  progress: number
  error: string | null
  remote?: RemoteFile
}

const UPLOAD_CONCURRENCY = 3
const POLL_MS = 1500
const PAGE_SIZES = [10, 25, 50]

let counter = 0
const newKey = () => `f${Date.now()}-${counter++}`

const CATEGORY_META: Record<Category, { label: string; icon: LucideIcon; tint: string }> = {
  image: { label: 'Images', icon: ImageIcon, tint: 'blue' },
  document: { label: 'Documents', icon: FileText, tint: 'amber' },
  audio: { label: 'Audio', icon: AudioLines, tint: 'violet' },
  data: { label: 'Data', icon: Braces, tint: 'teal' },
}

const STATUS_META: Record<Phase, { label: string; tone: string; icon: LucideIcon | null }> = {
  ready: { label: 'Ready', tone: 'neutral', icon: null },
  uploading: { label: 'Uploading', tone: 'info', icon: Upload },
  processing: { label: 'Converting', tone: 'violet', icon: LoaderCircle },
  done: { label: 'Converted', tone: 'ok', icon: CircleCheck },
  failed: { label: 'Failed', tone: 'danger', icon: CircleX },
}
const STATUS_RANK: Record<Phase, number> = { failed: 0, ready: 1, uploading: 2, processing: 3, done: 4 }

const busyPhase = (p: Phase) => p === 'uploading' || p === 'processing'

export default function App() {
  const [authed, setAuthed] = useState(() => !!session.get())

  useEffect(() => {
    session.onUnauthorized(() => {
      session.clear()
      setAuthed(false)
    })
    return session.subscribe(() => setAuthed(!!session.get()))
  }, [])

  return (
    <>
      {authed ? (
        <Converter
          onLogout={() => {
            session.clear()
            setAuthed(false)
          }}
        />
      ) : (
        <Login onSuccess={() => setAuthed(true)} />
      )}
      <TooltipLayer />
      <ToastHost />
    </>
  )
}

function pageList(page: number, pages: number): (number | 'gap')[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1)
  if (page <= 4) return [1, 2, 3, 4, 5, 'gap', pages]
  if (page >= pages - 3) return [1, 'gap', pages - 4, pages - 3, pages - 2, pages - 1, pages]
  return [1, 'gap', page - 1, page, page + 1, 'gap', pages]
}

function Converter({ onLogout }: { onLogout: () => void }) {
  const [catalog, setCatalog] = useState<FormatsResponse | null>(null)
  const [items, setItems] = useState<Item[]>([])
  const [running, setRunning] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [expiresAt, setExpiresAt] = useState<number | null>(null)
  const [query, setQuery] = useState('')
  const [catFilter, setCatFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [sort, setSort] = useState<{ key: SortKey; dir: Dir } | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [confirmClear, setConfirmClear] = useState(false)
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false)
  const [loggingOutAll, setLoggingOutAll] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const lastCheckRef = useRef(0)

  useEffect(() => {
    lastCheckRef.current = Date.now()
    api.formats().then(setCatalog).catch((e: Error) => showMessage(e.message, 'error'))
    return () => abortRef.current?.abort()
  }, [])

  useEffect(() => {
    const checkSession = () => {
      if (document.visibilityState !== 'visible') return
      const now = Date.now()
      if (now - lastCheckRef.current < 5000) return
      lastCheckRef.current = now
      api.session().catch(() => {})
    }
    document.addEventListener('visibilitychange', checkSession)
    window.addEventListener('focus', checkSession)
    return () => {
      document.removeEventListener('visibilitychange', checkSession)
      window.removeEventListener('focus', checkSession)
    }
  }, [])

  // "/" focuses the search field unless typing or a dialog is open.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return
      const el = document.activeElement
      if (el instanceof HTMLElement && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return
      if (document.querySelector('dialog[open]')) return
      e.preventDefault()
      searchRef.current?.focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  const byFormat = useMemo(() => new Map(catalog?.formats.map((f) => [f.format, f])), [catalog])

  const patch = useCallback((key: string, change: Partial<Item>) => {
    setItems((prev) => prev.map((it) => (it.key === key ? { ...it, ...change } : it)))
  }, [])

  function addFiles(files: FileList | File[]) {
    if (!catalog) return
    const added: Item[] = []
    const rejected: string[] = []
    for (const file of Array.from(files)) {
      const info = byFormat.get(extensionOf(file.name))
      const error = !info
        ? 'unsupported file type'
        : file.size > catalog.max_upload_bytes
          ? `larger than ${formatBytes(catalog.max_upload_bytes)}`
          : file.size === 0
            ? 'file is empty'
            : null
      if (error) {
        rejected.push(`${file.name}: ${error}`)
        continue
      }
      added.push({
        key: newKey(),
        file,
        category: info!.category,
        targets: info!.targets,
        target: info!.targets[0],
        phase: 'ready',
        progress: 0,
        error: null,
      })
    }
    const room = catalog.max_files_per_job - items.length
    if (added.length > room) {
      rejected.push(`Only ${catalog.max_files_per_job} files per batch; ${added.length - room} skipped`)
      added.length = Math.max(room, 0)
    }
    if (added.length) {
      setItems((prev) => [...prev, ...added])
      setPage(1)
    }
    if (rejected.length) {
      showMessage(
        rejected.length === 1 ? `${rejected[0]}.` : `${rejected.length} files were skipped. ${rejected[0]}.`,
        added.length ? 'warning' : 'error',
      )
    }
  }

  async function run() {
    const pending = items.filter((i) => i.phase === 'ready' || i.phase === 'failed')
    if (!pending.length || running) return
    setRunning(true)
    const abort = new AbortController()
    abortRef.current = abort
    pending.forEach((i) => patch(i.key, { phase: 'uploading', progress: 0, error: null, remote: undefined }))

    try {
      const job = await api.createJob(
        pending.map((i) => ({ name: i.file.name, size: i.file.size, target_format: i.target })),
      )
      setJobId(job.job_id)
      setExpiresAt(job.expires_at)

      const uploaded: string[] = []
      const idByKey = new Map<string, string>()
      let next = 0
      const worker = async () => {
        while (next < pending.length && !abort.signal.aborted) {
          const index = next++
          const item = pending[index]
          const slot = job.files[index]
          idByKey.set(item.key, slot.id)
          try {
            await uploadFile(slot.upload, item.file, (p) => patch(item.key, { progress: p }), abort.signal)
            await api.markUploaded(job.job_id, slot.id)
            patch(item.key, { phase: 'processing', progress: 1 })
            uploaded.push(item.key)
          } catch (e) {
            patch(item.key, { phase: 'failed', error: e instanceof Error ? e.message : 'Upload failed.' })
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, pending.length) }, worker))
      if (abort.signal.aborted || !uploaded.length) return

      await api.start(job.job_id)
      const results = await poll(job.job_id, idByKey, uploaded, abort.signal)
      if (results) {
        const { done, failed } = results
        if (failed && done) showMessage(`${done} converted, ${failed} failed.`, 'warning')
        else if (failed) showMessage(failed === 1 ? 'Conversion failed.' : `${failed} conversions failed.`, 'error')
        else showMessage(done === 1 ? 'File converted.' : `${done} files converted.`, 'success')
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Something went wrong.'
      const details = e instanceof ApiError ? e.details : undefined
      const byIndex = new Map((details ?? []).map((d) => [d.index, d.message]))
      pending.forEach((i, idx) => patch(i.key, { phase: 'failed', error: byIndex.get(idx) ?? message }))
      showMessage(details?.length ? 'Some files cannot be converted. Nothing was uploaded.' : message, 'error')
    } finally {
      setRunning(false)
      abortRef.current = null
    }
  }

  async function poll(id: string, idByKey: Map<string, string>, keys: string[], signal: AbortSignal) {
    const remoteToKey = new Map(keys.map((k) => [idByKey.get(k)!, k]))
    let failures = 0
    while (!signal.aborted) {
      await new Promise((r) => setTimeout(r, POLL_MS))
      try {
        const view = await api.job(id)
        failures = 0
        let open = 0
        let done = 0
        let failed = 0
        for (const rf of view.files) {
          const key = remoteToKey.get(rf.id)
          if (!key) continue
          if (rf.status === 'done') {
            done++
            patch(key, { phase: 'done', remote: rf, error: null })
          } else if (rf.status === 'failed') {
            failed++
            patch(key, { phase: 'failed', remote: rf, error: rf.error?.message ?? 'Conversion failed.' })
          } else open++
        }
        if (!open) return { done, failed }
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null
        if (++failures >= 5) throw e
      }
    }
    return null
  }

  function cancelUploads() {
    abortRef.current?.abort()
    setItems((prev) => prev.map((i) => (i.phase === 'uploading' ? { ...i, phase: 'ready', progress: 0 } : i)))
    showMessage('Uploads cancelled.', 'info')
  }

  async function clearAll() {
    abortRef.current?.abort()
    setItems([])
    setSelected(new Set())
    setQuery('')
    setCatFilter('all')
    setStatusFilter('all')
    const id = jobId
    setJobId(null)
    setExpiresAt(null)
    if (id) await api.deleteJob(id).catch(() => {})
    showMessage('All files cleared.', 'success')
  }

  async function logoutAllDevices() {
    if (loggingOutAll) return
    setLoggingOutAll(true)
    try {
      await api.logoutAll()
      showMessage('Signed out of all devices.', 'success')
      onLogout()
    } catch (e) {
      setLoggingOutAll(false)
      if (!(e instanceof ApiError && e.status === 401)) {
        showMessage(e instanceof Error ? e.message : 'Could not sign out of all devices.', 'error')
      }
    }
  }

  function removeKeys(keys: Set<string>) {
    setItems((prev) => prev.filter((i) => !keys.has(i.key) || busyPhase(i.phase)))
    setSelected(new Set())
  }

  function download(list: Item[]) {
    // Several signed-URL downloads from one gesture only work when staggered.
    list.filter((i) => i.remote?.download_url).forEach((i, n) => {
      setTimeout(() => {
        const a = document.createElement('a')
        a.href = i.remote!.download_url!
        a.download = i.remote!.output_name
        document.body.appendChild(a)
        a.click()
        a.remove()
      }, n * 400)
    })
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return items.filter(
      (i) =>
        (!q || i.file.name.toLowerCase().includes(q)) &&
        (catFilter === 'all' || i.category === catFilter) &&
        (statusFilter === 'all' || i.phase === statusFilter),
    )
  }, [items, query, catFilter, statusFilter])

  const sorted = useMemo(() => {
    if (!sort) return filtered
    const dir = sort.dir === 'asc' ? 1 : -1
    return [...filtered].sort((a, b) => {
      let c = 0
      if (sort.key === 'name') c = a.file.name.localeCompare(b.file.name, undefined, { numeric: true, sensitivity: 'base' })
      else if (sort.key === 'size') c = a.file.size - b.file.size
      else c = STATUS_RANK[a.phase] - STATUS_RANK[b.phase]
      return c * dir || a.key.localeCompare(b.key)
    })
  }, [filtered, sort])

  const pages = Math.max(1, Math.ceil(sorted.length / pageSize))
  const current = Math.min(page, pages)
  const rows = sorted.slice((current - 1) * pageSize, current * pageSize)

  useEffect(() => {
    if (page !== current) setPage(current)
  }, [page, current])

  const visibleKeys = useMemo(() => new Set(sorted.map((i) => i.key)), [sorted])
  const selectedVisible = [...selected].filter((k) => visibleKeys.has(k))
  const rowKeys = rows.map((r) => r.key)
  const allOnPage = rowKeys.length > 0 && rowKeys.every((k) => selected.has(k))
  const someOnPage = rowKeys.some((k) => selected.has(k))
  const selectAllRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = someOnPage && !allOnPage
  }, [someOnPage, allOnPage])

  function cycleSort(key: SortKey) {
    const first: Dir = key === 'size' ? 'desc' : 'asc'
    const second: Dir = first === 'asc' ? 'desc' : 'asc'
    setSort((s) => (!s || s.key !== key ? { key, dir: first } : s.dir === first ? { key, dir: second } : null))
    setPage(1)
  }

  const totals = useMemo(
    () => ({
      all: items.length,
      active: items.filter((i) => busyPhase(i.phase)).length,
      done: items.filter((i) => i.phase === 'done').length,
      failed: items.filter((i) => i.phase === 'failed').length,
    }),
    [items],
  )

  const pendingCount = items.filter((i) => i.phase === 'ready' || i.phase === 'failed').length
  const canRun = !running && pendingCount > 0
  const filtersOn = catFilter !== 'all' || statusFilter !== 'all' || query !== ''
  const accept = catalog ? catalog.formats.map((f) => `.${f.format}`).join(',') : undefined
  const maxLabel = catalog ? formatBytes(catalog.max_upload_bytes) : '2 GB'

  const catItems: MenuItem[] = [
    { value: 'all', label: 'All types' },
    ...(Object.keys(CATEGORY_META) as Category[]).map((c) => ({ value: c, label: CATEGORY_META[c].label })),
  ]
  const statusItems: MenuItem[] = [
    { value: 'all', label: 'All statuses' },
    ...(['ready', 'uploading', 'processing', 'done', 'failed'] as Phase[]).map((p) => ({
      value: p,
      label: STATUS_META[p].label,
      dot: STATUS_META[p].tone,
    })),
  ]

  const dropInput = (
    <input
      className="sr"
      type="file"
      multiple
      accept={accept}
      aria-label="Choose files to convert"
      onChange={(e) => {
        if (e.target.files) addFiles(e.target.files)
        e.target.value = ''
      }}
    />
  )
  const dropHandlers = {
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault()
      setDragging(true)
    },
    onDragLeave: () => setDragging(false),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault()
      setDragging(false)
      addFiles(e.dataTransfer.files)
    },
  }

  return (
    <>
      <div className="page-head-wrap">
        <header className="page-head">
          <div className="head-text">
            <span className="brand">
              <BrandMark size={30} />
              <h1 className="page-title">Converter</h1>
            </span>
            <p className="page-desc">Convert images, documents, audio and data files.</p>
          </div>
          <div className="head-actions">
            <ThemeToggle />
            <Dropdown
              items={[
                { value: 'this', label: 'Sign out', hint: 'This device', icon: <Icon as={LogOut} size={17} /> },
                {
                  value: 'all',
                  label: 'Sign out of all devices',
                  icon: <Icon as={MonitorOff} size={17} />,
                  danger: true,
                  disabled: loggingOutAll,
                },
              ]}
              label="Sign out options"
              align="end"
              onSelect={(v) => {
                if (v === 'this') onLogout()
                else if (v === 'all') setConfirmLogoutAll(true)
              }}
            >
              {(t) => (
                <button type="button" className="btn ghost sm" aria-label="Sign out options" {...t}>
                  <Icon as={LogOut} size={16} />
                  <span>Sign out</span>
                  <span className="chev">
                    <Icon as={ChevronDown} size={14} />
                  </span>
                </button>
              )}
            </Dropdown>
          </div>
        </header>
      </div>

      <main className="main">
        <section className="kpis" aria-label="File summary">
          <Kpi label="Files" value={totals.all} tone="neutral" icon={Files} />
          <Kpi label="In progress" value={totals.active} tone="violet" icon={LoaderCircle} />
          <Kpi label="Converted" value={totals.done} tone="ok" icon={CircleCheck} />
          <Kpi label="Failed" value={totals.failed} tone="danger" icon={CircleX} />
        </section>

        {items.length === 0 ? (
          <label className={`drop${dragging ? ' active' : ''}`} {...dropHandlers}>
            <span className="drop-tile">
              <Icon as={Upload} size={22} />
            </span>
            <span className="drop-title">Drop files here or click to browse</span>
            <span className="drop-text">Up to {maxLabel} per file. Pick a target format for each file.</span>
            {dropInput}
            {catalog && (
              <span className="drop-formats">
                {[...new Set(catalog.formats.map((f) => f.format))].map((f) => (
                  <span key={f} className="mini">
                    {f.toUpperCase()}
                  </span>
                ))}
              </span>
            )}
          </label>
        ) : (
          <>
            <label className={`drop compact${dragging ? ' active' : ''}`} {...dropHandlers}>
              <span className="drop-tile">
                <Icon as={Upload} size={18} />
              </span>
              <span>
                <span className="drop-title">Add more files</span>
                <span className="drop-text"> Drop here or click to browse</span>
              </span>
              {dropInput}
            </label>

            <div className="toolbar">
              <label className={`search${query ? ' has-text' : ''}`}>
                <Icon as={Search} size={17} />
                <span className="sr">Search files</span>
                <input
                  ref={searchRef}
                  type="search"
                  placeholder="Search files"
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value)
                    setPage(1)
                  }}
                />
                <kbd aria-hidden="true">/</kbd>
                {query && (
                  <button
                    type="button"
                    className="clear"
                    aria-label="Clear search"
                    onClick={() => {
                      setQuery('')
                      searchRef.current?.focus()
                    }}
                  >
                    <Icon as={X} size={15} />
                  </button>
                )}
              </label>
              <div className="tools">
                <Dropdown
                  items={catItems}
                  value={catFilter}
                  label="Filter by type"
                  align="end"
                  onSelect={(v) => {
                    setCatFilter(v)
                    setPage(1)
                  }}
                >
                  {(t) => (
                    <button type="button" className={`chip${catFilter !== 'all' ? ' on' : ''}`} {...t}>
                      <Icon as={Filter} size={16} />
                      <span className="chip-label">
                        {catFilter === 'all' ? 'All types' : CATEGORY_META[catFilter as Category].label}
                      </span>
                      <span className="chev">
                        <Icon as={ChevronDown} size={15} />
                      </span>
                    </button>
                  )}
                </Dropdown>
                <Dropdown
                  items={statusItems}
                  value={statusFilter}
                  label="Filter by status"
                  align="end"
                  onSelect={(v) => {
                    setStatusFilter(v)
                    setPage(1)
                  }}
                >
                  {(t) => (
                    <button type="button" className={`chip${statusFilter !== 'all' ? ' on' : ''}`} {...t}>
                      <span className="chip-label">
                        {statusFilter === 'all' ? 'All statuses' : STATUS_META[statusFilter as Phase].label}
                      </span>
                      <span className="chev">
                        <Icon as={ChevronDown} size={15} />
                      </span>
                    </button>
                  )}
                </Dropdown>
                {filtersOn && (
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={() => {
                      setQuery('')
                      setCatFilter('all')
                      setStatusFilter('all')
                    }}
                  >
                    Clear filters
                  </button>
                )}
                <button type="button" className="btn danger-ghost sm" onClick={() => setConfirmClear(true)}>
                  <Icon as={Trash2} size={16} />
                  Clear all
                </button>
              </div>
            </div>

            <div className="table-bar">
              <span className="table-bar-text">
                {pendingCount > 0
                  ? `${pendingCount} ${pendingCount === 1 ? 'file' : 'files'} ready to convert`
                  : running
                    ? 'Working on your files'
                    : 'Nothing left to convert'}
              </span>
              <div className="table-bar-actions">
                {running && (
                  <button type="button" className="btn secondary sm" onClick={cancelUploads}>
                    Cancel uploads
                  </button>
                )}
                <button
                  type="button"
                  className={`btn primary${running ? ' is-busy' : ''}`}
                  aria-disabled={running || !canRun || undefined}
                  data-tip={!canRun && !running ? 'Nothing left to convert' : undefined}
                  onClick={() => canRun && run()}
                >
                  {running && <span className="spinner" aria-hidden="true" />}
                  {running ? 'Converting' : pendingCount > 1 ? `Convert ${pendingCount} files` : 'Convert'}
                </button>
              </div>
            </div>

            <section className="panel" aria-label="Files">
              {selectedVisible.length > 0 && (
                <div className="bulk">
                  <span>
                    {selectedVisible.length} {selectedVisible.length === 1 ? 'file' : 'files'} selected
                  </span>
                  <span className="spacer" />
                  <button
                    type="button"
                    className="btn secondary sm"
                    onClick={() => download(items.filter((i) => selected.has(i.key)))}
                  >
                    <Icon as={Download} size={16} />
                    Download
                  </button>
                  <button type="button" className="btn secondary sm" onClick={() => removeKeys(selected)}>
                    <Icon as={Trash2} size={16} />
                    Remove
                  </button>
                  <button type="button" className="btn ghost sm" onClick={() => setSelected(new Set())}>
                    Clear selection
                  </button>
                </div>
              )}
              <div className="table-wrap">
                <table className="grid">
                  <thead>
                    <tr>
                      <th scope="col" className="c-check">
                        <input
                          ref={selectAllRef}
                          type="checkbox"
                          className="cb"
                          aria-label="Select all files on this page"
                          checked={allOnPage}
                          onChange={() =>
                            setSelected((prev) => {
                              const next = new Set(prev)
                              rowKeys.forEach((k) => (allOnPage ? next.delete(k) : next.add(k)))
                              return next
                            })
                          }
                        />
                      </th>
                      <SortTh label="File" k="name" sort={sort} onSort={cycleSort} />
                      <SortTh label="Size" k="size" sort={sort} onSort={cycleSort} num />
                      <SortTh label="Status" k="status" sort={sort} onSort={cycleSort} />
                      <th scope="col">Convert to</th>
                      <th scope="col" className="c-actions">
                        <span className="sr">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.length === 0 ? (
                      <tr className="empty-row">
                        <td colSpan={6}>
                          <div className="empty-box">
                            <span className="tile">
                              <Icon as={Search} size={22} />
                            </span>
                            <div className="title">No files match these filters</div>
                            <div className="text">Try a different type, status or search.</div>
                            <button
                              type="button"
                              className="btn secondary"
                              onClick={() => {
                                setQuery('')
                                setCatFilter('all')
                                setStatusFilter('all')
                              }}
                            >
                              Clear filters
                            </button>
                          </div>
                        </td>
                      </tr>
                    ) : (
                      rows.map((item) => (
                        <Row
                          key={item.key}
                          item={item}
                          selected={selected.has(item.key)}
                          onSelect={() =>
                            setSelected((prev) => {
                              const next = new Set(prev)
                              if (!next.delete(item.key)) next.add(item.key)
                              return next
                            })
                          }
                          onTarget={(t) => patch(item.key, { target: t })}
                          onRemove={() => removeKeys(new Set([item.key]))}
                        />
                      ))
                    )}
                  </tbody>
                </table>
              </div>
              <footer className="panel-foot">
                <div className="foot-left">
                  <span className="rows-label">
                    <span className="lbl">Rows per page</span>
                    <Dropdown
                      items={PAGE_SIZES.map((n) => ({ value: String(n), label: String(n) }))}
                      value={String(pageSize)}
                      label="Rows per page"
                      onSelect={(v) => {
                        const size = Number(v)
                        setPage(Math.floor(((current - 1) * pageSize) / size) + 1)
                        setPageSize(size)
                      }}
                    >
                      {(t) => (
                        <button type="button" className="size-btn" {...t} aria-label={`Rows per page: ${pageSize}`}>
                          {pageSize}
                          <span className="chev">
                            <Icon as={ChevronDown} size={14} />
                          </span>
                        </button>
                      )}
                    </Dropdown>
                  </span>
                  <span className="foot-range">
                    {sorted.length === 0
                      ? 'No files to show'
                      : `${(current - 1) * pageSize + 1}–${Math.min(current * pageSize, sorted.length)} of ${sorted.length}`}
                  </span>
                </div>
                {pages > 1 && (
                  <nav className="pager" aria-label="Pagination">
                    <button type="button" className="pg" aria-label="First page" disabled={current === 1} onClick={() => setPage(1)}>
                      <Icon as={ChevronsLeft} size={16} />
                    </button>
                    <button type="button" className="pg" aria-label="Previous page" disabled={current === 1} onClick={() => setPage(current - 1)}>
                      <Icon as={ChevronLeft} size={16} />
                    </button>
                    {pageList(current, pages).map((p, i) =>
                      p === 'gap' ? (
                        <span key={`g${i}`} className="pg-gap" aria-hidden="true">
                          …
                        </span>
                      ) : (
                        <button
                          key={p}
                          type="button"
                          className="pg pg-num"
                          aria-current={p === current ? 'page' : undefined}
                          aria-label={`Page ${p}`}
                          onClick={() => setPage(p)}
                        >
                          {p}
                        </button>
                      ),
                    )}
                    <span className="pager-status">
                      Page {current} of {pages}
                    </span>
                    <button type="button" className="pg" aria-label="Next page" disabled={current === pages} onClick={() => setPage(current + 1)}>
                      <Icon as={ChevronRight} size={16} />
                    </button>
                    <button type="button" className="pg" aria-label="Last page" disabled={current === pages} onClick={() => setPage(pages)}>
                      <Icon as={ChevronsRight} size={16} />
                    </button>
                  </nav>
                )}
              </footer>
            </section>

            {expiresAt && totals.done > 0 && (
              <p className="muted" style={{ fontSize: 13, marginTop: 14 }}>
                Converted files are deleted automatically on{' '}
                {new Date(expiresAt * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}.
              </p>
            )}
            {totals.done > 1 && (
              <p style={{ marginTop: 6 }}>
                <button type="button" className="btn soft sm" onClick={() => download(items)}>
                  <Icon as={Download} size={16} />
                  Download all converted
                </button>
              </p>
            )}
          </>
        )}
      </main>

      <ConfirmDialog
        open={confirmClear}
        title="Clear all files?"
        description={`This removes ${items.length} ${items.length === 1 ? 'file' : 'files'} from the list and deletes the converted copies stored on the server.`}
        cancelLabel="Keep files"
        confirmLabel="Clear all"
        onConfirm={clearAll}
        onClose={() => setConfirmClear(false)}
      />

      <ConfirmDialog
        open={confirmLogoutAll}
        title="Sign out of all devices?"
        description="This ends every active session on all browsers and devices. You will need to sign in again."
        cancelLabel="Stay signed in"
        confirmLabel="Sign out all devices"
        onConfirm={logoutAllDevices}
        onClose={() => setConfirmLogoutAll(false)}
      />
    </>
  )
}

function Kpi({ label, value, tone, icon }: { label: string; value: number; tone: string; icon: LucideIcon }) {
  return (
    <div className={`kpi t-${tone}`}>
      <div className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className="kpi-tile">
          <Icon as={icon} size={16} />
        </span>
      </div>
      <div className="kpi-num">{value}</div>
    </div>
  )
}

function SortTh({
  label,
  k,
  sort,
  onSort,
  num,
}: {
  label: string
  k: SortKey
  sort: { key: SortKey; dir: Dir } | null
  onSort: (k: SortKey) => void
  num?: boolean
}) {
  const on = sort?.key === k
  return (
    <th scope="col" className={num ? 'c-num' : undefined} aria-sort={on ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
      <button type="button" className={`th-sort${on ? ' on' : ''}`} onClick={() => onSort(k)}>
        {label}
        <span className="sort-ico">
          <Icon as={!on ? ChevronsUpDown : sort!.dir === 'asc' ? ArrowUp : ArrowDown} size={14} sw={2} />
        </span>
      </button>
    </th>
  )
}

function Row({
  item,
  selected,
  onSelect,
  onTarget,
  onRemove,
}: {
  item: Item
  selected: boolean
  onSelect: () => void
  onTarget: (t: string) => void
  onRemove: () => void
}) {
  const { phase } = item
  const meta = STATUS_META[phase]
  const cat = item.category ? CATEGORY_META[item.category] : null
  const locked = busyPhase(phase) || phase === 'done'
  const lockReason = phase === 'done' ? 'Already converted' : 'Conversion in progress'
  const ext = extensionOf(item.file.name)

  return (
    <tr className={selected ? 'sel' : undefined}>
      <td className="c-check">
        <input type="checkbox" className="cb" aria-label={`Select ${item.file.name}`} checked={selected} onChange={onSelect} />
      </td>
      <td className="c-main">
        <div className="person">
          <span className={`ftile t-${cat?.tint ?? 'neutral'}`} aria-hidden="true">
            {ext.slice(0, 4)}
          </span>
          <div className="person-text">
            <span className="name">{item.file.name}</span>
            <span className="sub">{cat?.label.replace(/s$/, '') ?? 'File'}</span>
            {phase === 'uploading' && (
              <span className="meter" aria-hidden="true">
                <span style={{ width: `${item.progress * 100}%` }} />
              </span>
            )}
          </div>
        </div>
      </td>
      <td className="c-num" data-label="Size">
        {formatBytes(item.file.size)}
      </td>
      <td data-label="Status">
        <div className="stack">
          <span className={`badge t-${meta.tone}`}>
            {meta.icon ? (
              <span className={phase === 'processing' ? 'spin' : undefined}>
                <Icon as={meta.icon} size={14} sw={2} />
              </span>
            ) : (
              <span className="dot" aria-hidden="true" />
            )}
            {phase === 'uploading' ? `Uploading ${Math.round(item.progress * 100)}%` : meta.label}
          </span>
          {item.error && <span className="err-note">{item.error}</span>}
          {phase === 'done' && item.remote && (
            <span className="muted" style={{ fontSize: 12.5 }}>
              {item.remote.output_size ? formatBytes(item.remote.output_size) : ''}
              {item.remote.duration_ms ? ` · ${(item.remote.duration_ms / 1000).toFixed(1)}s` : ''}
            </span>
          )}
        </div>
      </td>
      <td data-label="Convert to">
        {locked ? (
          <button
            type="button"
            className="size-btn"
            aria-disabled="true"
            aria-label={`Convert to ${(phase === 'done' ? item.remote?.target_format ?? item.target : item.target).toUpperCase()}. ${lockReason}`}
            data-tip={lockReason}
          >
            {(phase === 'done' ? item.remote?.target_format ?? item.target : item.target).toUpperCase()}
          </button>
        ) : (
          <Dropdown
            items={item.targets.map((t) => ({ value: t, label: t.toUpperCase() }))}
            value={item.target}
            label={`Convert ${item.file.name} to`}
            onSelect={onTarget}
          >
            {(t) => (
              <button type="button" className="size-btn" {...t} aria-label={`Convert ${item.file.name} to ${item.target.toUpperCase()}`}>
                {item.target.toUpperCase()}
                <span className="chev">
                  <Icon as={ChevronDown} size={14} />
                </span>
              </button>
            )}
          </Dropdown>
        )}
      </td>
      <td className="c-actions">
        {phase === 'done' && item.remote?.download_url ? (
          <a className="btn soft sm" href={item.remote.download_url} download={item.remote.output_name}>
            <Icon as={Download} size={16} />
            Download
          </a>
        ) : (
          <button
            type="button"
            className="icon-btn danger"
            aria-label={busyPhase(phase) ? `Remove ${item.file.name}. Conversion in progress` : `Remove ${item.file.name}`}
            aria-disabled={busyPhase(phase) || undefined}
            data-tip={busyPhase(phase) ? 'Conversion in progress' : 'Remove'}
            onClick={() => !busyPhase(phase) && onRemove()}
          >
            <Icon as={Trash2} />
          </button>
        )}
      </td>
    </tr>
  )
}
