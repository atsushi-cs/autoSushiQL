// In dev, Vite runs on :5173 and the FastAPI backend on :8000 (CORS is enabled
// for the dev origin). In production the built app is served by FastAPI itself,
// so relative URLs work.
const API_BASE = import.meta.env.DEV ? 'http://localhost:8000' : ''

export async function listDatabases() {
  const res = await fetch(`${API_BASE}/databases`)
  if (!res.ok) throw new Error(`Failed to list databases (${res.status})`)
  return res.json()
}

export async function uploadDatabase(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API_BASE}/databases/upload`, { method: 'POST', body: form })
  const body = await res.json()
  if (!res.ok) throw new Error(body.detail || `Upload failed (${res.status})`)
  return body
}

export async function connectDatabase(databaseUrl) {
  const res = await fetch(`${API_BASE}/databases/connect`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ database_url: databaseUrl }),
  })
  const body = await res.json()
  if (!res.ok) throw new Error(body.detail || `Connect failed (${res.status})`)
  return body
}

// POSTs the question and invokes onEvent(event) for each NDJSON line as it arrives.
export async function streamAsk(question, databaseId, onEvent) {
  const res = await fetch(`${API_BASE}/ask/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, database_id: databaseId }),
  })
  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      detail = (await res.json()).detail || detail
    } catch { /* keep default */ }
    throw new Error(detail)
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
    for (const line of lines) {
      if (line.trim()) onEvent(JSON.parse(line))
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer))
}
