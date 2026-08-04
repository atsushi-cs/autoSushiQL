import { useEffect, useRef, useState } from 'react'
import { listDatabases, uploadDatabase, connectDatabase, streamAsk } from './api'
import Composer from './components/Composer'
import Message from './components/Message'

export default function App() {
  const [messages, setMessages] = useState([])
  const [streaming, setStreaming] = useState(false)
  const [databases, setDatabases] = useState([{ database_id: 'default', label: 'Chinook (sample)' }])
  const [activeDb, setActiveDb] = useState('default')
  const [busyLabel, setBusyLabel] = useState('')
  const [toast, setToast] = useState('')
  const scrollRef = useRef(null)

  const isHero = messages.length === 0

  useEffect(() => {
    listDatabases().then(setDatabases).catch(() => {})
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages])

  const showToast = (text) => {
    setToast(text)
    setTimeout(() => setToast(''), 4000)
  }

  const updateLast = (updater) => {
    setMessages((prev) => {
      const next = [...prev]
      next[next.length - 1] = updater(next[next.length - 1])
      return next
    })
  }

  const send = async (question) => {
    setMessages((prev) => [
      ...prev,
      { role: 'user', content: question },
      { role: 'assistant', toolEvents: [], answer: '', data: null, error: '', streaming: true },
    ])
    setStreaming(true)
    try {
      await streamAsk(question, activeDb, (event) => {
        if (event.type === 'final') {
          updateLast((m) => ({ ...m, answer: event.answer, streaming: false }))
        } else if (event.type === 'data') {
          updateLast((m) => ({ ...m, data: event }))
        } else if (event.type === 'error') {
          updateLast((m) => ({ ...m, error: event.detail, streaming: false }))
        } else {
          // text / tool_call / tool_result all land in the thinking log
          updateLast((m) => ({ ...m, toolEvents: [...m.toolEvents, event] }))
        }
      })
    } catch (e) {
      updateLast((m) => ({ ...m, error: e.message, streaming: false }))
    } finally {
      updateLast((m) => ({ ...m, streaming: false }))
      setStreaming(false)
    }
  }

  const handleUpload = async (file) => {
    setBusyLabel(`Uploading ${file.name}…`)
    try {
      const db = await uploadDatabase(file)
      setDatabases((prev) => [...prev, db])
      setActiveDb(db.database_id)
      showToast(`Connected ${db.label}`)
    } catch (e) {
      showToast(e.message)
    } finally {
      setBusyLabel('')
    }
  }

  const handleConnectUrl = async (url) => {
    setBusyLabel('Connecting…')
    try {
      const db = await connectDatabase(url)
      setDatabases((prev) => [...prev, db])
      setActiveDb(db.database_id)
      showToast(`Connected ${db.label}`)
    } catch (e) {
      showToast(e.message)
    } finally {
      setBusyLabel('')
    }
  }

  return (
    <div className={`app ${isHero ? 'hero' : 'chat'}`}>
      <header className="topbar">
        <span className="wordmark">autoSushiQL</span>
      </header>

      <main className="scroll-area" ref={scrollRef}>
        <div className="thread">
          {messages.map((m, i) => <Message key={i} message={m} />)}
        </div>
      </main>

      <div className="hero-block" aria-hidden={!isHero}>
        <h1>autoSushiQL</h1>
        <p>Ask questions about your database in plain English.</p>
      </div>

      <div className="composer-wrap">
        <Composer
          onSend={send}
          disabled={streaming}
          databases={databases}
          activeDb={activeDb}
          onSelectDb={setActiveDb}
          onUploadFile={handleUpload}
          onConnectUrl={handleConnectUrl}
          busyLabel={busyLabel}
        />
        <div className="composer-hint">
          {isHero ? 'Upload a SQLite file with + or query the sample music store.' : ''}
        </div>
      </div>

      <div className="bottom-spacer" />

      {toast && <div className="toast">{toast}</div>}
    </div>
  )
}
