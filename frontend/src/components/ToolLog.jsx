import { useState, useEffect } from 'react'

function truncate(s, n) {
  if (!s) return ''
  return s.length > n ? s.slice(0, n) + ' …' : s
}

// The "thinking" drawer: a running log of the agent's tool calls. Open while
// streaming, auto-collapses when the answer lands (still toggleable).
export default function ToolLog({ entries, streaming }) {
  const [open, setOpen] = useState(true)
  const [userToggled, setUserToggled] = useState(false)

  useEffect(() => {
    if (!streaming && !userToggled) setOpen(false)
  }, [streaming, userToggled])

  if (entries.length === 0 && !streaming) return null

  const queryCount = entries.filter((e) => e.type === 'tool_call' && e.name === 'run_query').length
  const label = streaming
    ? queryCount === 0 ? 'Thinking' : `Running query ${queryCount}`
    : `Ran ${queryCount} ${queryCount === 1 ? 'query' : 'queries'}`

  return (
    <div className={`tool-log ${open ? 'open' : ''}`}>
      <button
        type="button"
        className="tool-log-header"
        onClick={() => { setOpen(!open); setUserToggled(true) }}
        aria-expanded={open}
      >
        <span className={`chevron ${open ? 'down' : ''}`}>›</span>
        <span className={streaming ? 'shimmer' : ''}>{label}</span>
        {streaming && <span className="pulse-dot" aria-hidden="true" />}
      </button>
      {open && (
        <div className="tool-log-body">
          {entries.map((entry, i) => {
            if (entry.type === 'text') {
              return <div key={i} className="tool-log-text">{entry.content}</div>
            }
            if (entry.type === 'tool_call') {
              return (
                <div key={i} className="tool-log-call">
                  <span className="tool-log-tag">{entry.sql ? 'SQL' : 'TOOL'}</span>
                  <code>{entry.sql || `${entry.name} ${JSON.stringify(entry.arguments ?? {})}`}</code>
                </div>
              )
            }
            // tool_result
            const isError = entry.content?.startsWith('Error:')
            return (
              <div key={i} className={`tool-log-result ${isError ? 'error' : ''}`}>
                <span className="tool-log-tag">{isError ? 'ERROR' : 'RESULT'}</span>
                <code>{truncate(entry.content, 300)}</code>
              </div>
            )
          })}
          {streaming && entries.length === 0 && (
            <div className="tool-log-text">Waiting for the model…</div>
          )}
        </div>
      )}
    </div>
  )
}
