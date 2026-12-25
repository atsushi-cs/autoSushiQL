// In dev, Vite runs on :5173 and the FastAPI backend on :8000 (CORS is enabled
// for the dev origin). In production the built app is served by FastAPI itself,
// so relative URLs work.
const API_BASE = import.meta.env.DEV ? 'http://localhost:8000' : ''

async function request(path, options, failure) {
  const res = await fetch(`${API_BASE}${path}`, options)
  if (res.ok) return res
  let detail = `${failure} (${res.status})`
  try {
    const body = await res.json()
    // FastAPI sends a list here when the request itself is invalid
    detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join('; ') : body.detail || detail
  } catch { /* not JSON; keep the default */ }
  throw new Error(detail)
}

const postJson = (body, extra = {}) => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
  ...extra,
})

export async function listDatabases() {
  return (await request('/databases', {}, 'Failed to list databases')).json()
}

export async function listModels() {
  return (await request('/models', {}, 'Failed to list models')).json()
}

export async function uploadDatabase(file) {
  const form = new FormData()
  form.append('file', file)
  return (await request('/databases/upload', { method: 'POST', body: form }, 'Upload failed')).json()
}

export async function connectDatabase(databaseUrl) {
  return (await request('/databases/connect', postJson({ database_url: databaseUrl }), 'Connect failed')).json()
}

export async function runSql(sql, databaseId) {
  return (await request('/query', postJson({ sql, database_id: databaseId }), 'Query failed')).json()
}

// Downloads the full result. Resolves to the row count if even the export had to stop early.
export async function downloadCsv(sql, databaseId) {
  const res = await request('/query/csv', postJson({ sql, database_id: databaseId }), 'Export failed')
  const url = URL.createObjectURL(await res.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = 'result.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  return res.headers.get('X-Truncated') === 'true' ? Number(res.headers.get('X-Row-Count')) : null
}

// POSTs the question and invokes onEvent(event) for each NDJSON line as it arrives.
// Aborting `signal` also stops the model on the server.
export async function streamAsk({ question, databaseId, model, history, signal }, onEvent) {
  const res = await request(
    '/ask/stream',
    postJson({ question, database_id: databaseId, model, history }, { signal }),
    'Request failed',
  )

  let finished = false
  const handleLine = (line) => {
    if (!line.trim()) return
    const event = JSON.parse(line)
    if (event.type === 'final' || event.type === 'error') finished = true
    onEvent(event)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() // last element is a partial line (or empty)
    lines.forEach(handleLine)
  }
  handleLine(buffer)
  if (!finished) throw new Error('The connection closed before the answer was finished.')
}
