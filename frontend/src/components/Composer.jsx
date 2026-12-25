import { useRef, useState, useEffect } from 'react'

export default function Composer({
  onSend, onStop, streaming, canFollowUp, disabled, databases, activeDb, onSelectDb,
  models, activeModel, onSelectModel, onUploadFile, onConnectUrl, busyLabel,
}) {
  const [value, setValue] = useState('')
  const [followUp, setFollowUp] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [showUrlForm, setShowUrlForm] = useState(false)
  const [url, setUrl] = useState('')
  const textareaRef = useRef(null)
  const fileRef = useRef(null)
  const menuRef = useRef(null)

  useEffect(() => {
    const el = textareaRef.current
    if (el) {
      el.style.height = 'auto'
      el.style.height = Math.min(el.scrollHeight, 200) + 'px'
    }
  }, [value])

  useEffect(() => {
    if (!menuOpen) return
    const close = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false)
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [menuOpen])

  const submit = () => {
    const q = value.trim()
    if (!q || disabled) return
    setValue('')
    onSend(q, followUp && canFollowUp)
    // off again each time: small models get unrelated questions wrong when they see earlier SQL
    setFollowUp(false)
  }

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <div className="composer">
      {showUrlForm && (
        <form
          className="url-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (url.trim()) {
              onConnectUrl(url.trim())
              setUrl('')
              setShowUrlForm(false)
            }
          }}
        >
          <input
            type="text"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="postgresql+psycopg2://user:pass@host:5432/dbname"
            autoFocus
          />
          <button type="submit">Connect</button>
          <button type="button" className="ghost" onClick={() => setShowUrlForm(false)}>Cancel</button>
        </form>
      )}

      <textarea
        ref={textareaRef}
        rows={1}
        maxLength={10000}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder="Ask a question about your data…"
        aria-label="Question"
      />

      <div className="composer-bar">
        <div className="composer-left">
          <div className="attach-wrap" ref={menuRef}>
            <button
              type="button"
              className="icon-btn"
              title="Add a database"
              aria-label="Add a database"
              onClick={() => setMenuOpen(!menuOpen)}
            >
              +
            </button>
            {menuOpen && (
              <div className="attach-menu">
                <button type="button" onClick={() => { fileRef.current?.click(); setMenuOpen(false) }}>
                  Upload SQLite file…
                </button>
                <button type="button" onClick={() => { setShowUrlForm(true); setMenuOpen(false) }}>
                  Connect via URL…
                </button>
              </div>
            )}
            <input
              ref={fileRef}
              type="file"
              accept=".sqlite,.sqlite3,.db"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) onUploadFile(f)
                e.target.value = ''
              }}
            />
          </div>

          <select
            className="db-select"
            value={activeDb}
            onChange={(e) => onSelectDb(e.target.value)}
            title="Active database"
          >
            {databases.map((db) => (
              <option key={db.database_id} value={db.database_id}>{db.label}</option>
            ))}
          </select>

          <select
            className="db-select"
            value={activeModel}
            onChange={(e) => onSelectModel(e.target.value)}
            title="Model"
            aria-label="Model"
          >
            {!activeModel && <option value="">Pick a model</option>}
            {[...new Set(models.map((m) => m.group))].map((group) => (
              <optgroup key={group} label={group}>
                {models.filter((m) => m.group === group).map((m) => (
                  <option key={m.id} value={m.id}>{m.label}</option>
                ))}
              </optgroup>
            ))}
          </select>

          {canFollowUp && (
            <button
              type="button"
              className={`pill-btn follow-up ${followUp ? 'active' : ''}`}
              aria-pressed={followUp}
              onClick={() => setFollowUp(!followUp)}
              title="Turn on for questions that build on the last answer, like “and in 2012?”"
            >
              Follow up
            </button>
          )}

          {busyLabel && <span className="composer-busy">{busyLabel}</span>}
        </div>

        {streaming ? (
          <button type="button" className="send-btn" onClick={onStop} aria-label="Stop" title="Stop">
            <span className="stop-icon" />
          </button>
        ) : (
          <button
            type="button"
            className="send-btn"
            onClick={submit}
            disabled={disabled || !value.trim()}
            aria-label="Send"
            title="Send"
          >
            ↑
          </button>
        )}
      </div>
    </div>
  )
}
