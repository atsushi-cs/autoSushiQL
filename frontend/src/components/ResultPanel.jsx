import { useState } from 'react'
import { downloadCsv, runSql } from '../api'
import ResultTable from './ResultTable'
import ChartBuilder from './ChartBuilder'

// One query result: table, chart, CSV export, and an editor for the SQL behind it.
export default function ResultPanel({ result, visible, databaseId, onEdit, onNotice }) {
  const [showChart, setShowChart] = useState(false)
  const [draft, setDraft] = useState(null) // null = editor closed
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)

  const run = async () => {
    setBusy('run')
    setError('')
    try {
      onEdit(await runSql(draft, databaseId))
      setVersion((v) => v + 1) // new columns, so the chart starts over
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  const exportCsv = async () => {
    setBusy('csv')
    try {
      const cutAt = await downloadCsv(result.sql, databaseId)
      if (cutAt !== null) {
        onNotice(`The result is very large, so the file has only the first ${cutAt.toLocaleString()} rows.`)
      }
    } catch (e) {
      onNotice(e.message)
    } finally {
      setBusy('')
    }
  }

  return (
    <>
      {result.edited && (
        <div className="msg-note">Showing your edited query. The answer above is from the original one.</div>
      )}
      {visible && <ResultTable data={result} />}
      <div className="result-actions">
        {result.rows.length > 0 && (
          <button
            type="button"
            className={`pill-btn ${showChart ? 'active' : ''}`}
            onClick={() => setShowChart(!showChart)}
          >
            {showChart ? 'Hide chart' : 'Generate chart'}
          </button>
        )}
        <button
          type="button"
          className={`pill-btn ${draft !== null ? 'active' : ''}`}
          onClick={() => { setDraft(draft === null ? result.sql : null); setError('') }}
        >
          {draft === null ? 'Edit SQL' : 'Close editor'}
        </button>
        <button type="button" className="pill-btn" onClick={exportCsv} disabled={busy !== ''}>
          {busy === 'csv' ? 'Exporting…' : 'Download CSV'}
        </button>
      </div>

      {draft !== null && (
        <div className="sql-editor">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !busy && draft.trim()) run()
            }}
            rows={Math.min(14, Math.max(4, draft.split('\n').length + 1))}
            spellCheck={false}
            aria-label="SQL query"
          />
          {error && <div className="msg-error">{error}</div>}
          <div className="result-actions">
            <button type="button" className="pill-btn primary" onClick={run} disabled={busy !== '' || !draft.trim()}>
              {busy === 'run' ? 'Running…' : 'Run'}
            </button>
            <span className="msg-note">Read-only: only SELECT queries run.</span>
          </div>
        </div>
      )}

      {showChart && result.rows.length > 0 && <ChartBuilder key={version} data={result} />}
    </>
  )
}
