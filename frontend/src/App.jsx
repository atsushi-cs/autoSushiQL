import { useEffect, useRef, useState } from 'react'
import { listDatabases, listModels, uploadDatabase, connectDatabase, streamAsk } from './api'
import Composer from './components/Composer'
import Message from './components/Message'

const MAX_HISTORY_TURNS = 5 // the backend accepts at most this many

// The conversation a follow-up belongs to: the last answer, plus the ones it followed up on.
// Stops at a change of database or of where the model runs, so that what was asked of a
// local model never reaches a cloud one.
function buildHistory(messages, databaseId, destination) {
  const turns = []
  for (const m of messages.toReversed()) {
    if (m.role !== 'assistant' || !m.answer) continue
    if (m.databaseId !== databaseId || m.destination !== destination) break
    const latest = m.results[m.results.length - 1]
    // once the SQL was edited, the old answer no longer describes the result
    turns.unshift({ question: m.question, sql: latest?.sql ?? null, answer: latest?.edited ? null : m.answer })
    if (!m.followUp || turns.length === MAX_HISTORY_TURNS) break
  }
  return turns
}

let nextMessageId = 0

export default function App() {
  const [messages, setMessages] = useState([])
  const [streaming, setStreaming] = useState(false)
  const [databases, setDatabases] = useState([])
  const [activeDb, setActiveDb] = useState('')
  const [models, setModels] = useState([])
  const [activeModel, setActiveModel] = useState('')
  const [modelNotice, setModelNotice] = useState('')
  const [busyLabel, setBusyLabel] = useState('')
  const [toast, setToast] = useState('')
  const scrollRef = useRef(null)
  const abortRef = useRef(null)

  const isHero = messages.length === 0
  const destination = models.find((m) => m.id === activeModel)?.group
  const thread = buildHistory(messages, activeDb, destination)

  const loadModels = () => {
    listModels()
      .then((listed) => {
        setModels(listed.models)
        setActiveModel((current) => current || listed.default || '')
        setModelNotice(listed.notice || '')
      })
      .catch((e) => setModelNotice(e.message))
  }

  useEffect(() => {
    listDatabases()
      .then((listed) => {
        // merge, so a slow first listing can't drop a database added in the meantime
        setDatabases((prev) => [
          ...listed,
          ...prev.filter((p) => !listed.some((d) => d.database_id === p.database_id)),
        ])
        setActiveDb((current) => current || listed[0]?.database_id || '')
      })
      .catch(() => showToast('Could not reach the backend'))
    loadModels()
  }, [])

  // follow the conversation while it streams, but don't jump when an old result is edited
  useEffect(() => {
    const el = scrollRef.current
    if (el && streaming) el.scrollTop = el.scrollHeight
  }, [messages, streaming])

  const showToast = (text) => {
    setToast(text)
    setTimeout(() => setToast(''), 4000)
  }

  const updateMessage = (id, updater) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? updater(m) : m)))
  }

  const send = async (question, followUp) => {
    const id = ++nextMessageId
    const history = followUp ? thread : []
    const update = (updater) => updateMessage(id, updater)
    setMessages((prev) => [
      ...prev,
      { id: `q${id}`, role: 'user', content: question },
      {
        id, role: 'assistant', question, followUp, destination, databaseId: activeDb, toolEvents: [], answer: '',
        results: [], error: '', stopped: false, streaming: true,
      },
    ])
    setStreaming(true)
    const controller = new AbortController()
    abortRef.current = controller
    try {
      await streamAsk({
        question, databaseId: activeDb, model: activeModel, history, signal: controller.signal,
      }, (event) => {
        if (event.type === 'final') {
          update((m) => ({ ...m, answer: event.answer, grounded: event.grounded, streaming: false }))
        } else if (event.type === 'data') {
          update((m) => ({ ...m, results: [...m.results, event] }))
        } else if (event.type === 'error') {
          update((m) => ({ ...m, error: event.detail, streaming: false }))
        } else {
          // text / tool_call / tool_result all land in the thinking log
          update((m) => ({ ...m, toolEvents: [...m.toolEvents, event] }))
        }
      })
    } catch (e) {
      if (controller.signal.aborted) update((m) => ({ ...m, stopped: true }))
      else update((m) => ({ ...m, error: e.message }))
    } finally {
      update((m) => ({ ...m, streaming: false }))
      setStreaming(false)
    }
  }

  const editResult = (id, index, result) => {
    updateMessage(id, (m) => ({
      ...m, results: m.results.map((r, i) => (i === index ? { ...result, edited: true } : r)),
    }))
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
          {messages.map((m) => (
            <Message
              key={m.id}
              message={m}
              onEditResult={(index, result) => editResult(m.id, index, result)}
              onNotice={showToast}
            />
          ))}
        </div>
      </main>

      <div className="hero-block" aria-hidden={!isHero}>
        <h1>autoSushiQL</h1>
        <p>Ask questions about your database in plain English.</p>
      </div>

      <div className="composer-wrap">
        <Composer
          onSend={send}
          onStop={() => abortRef.current?.abort()}
          streaming={streaming}
          canFollowUp={thread.length > 0}
          disabled={streaming || !!busyLabel || !activeDb || !activeModel}
          databases={databases}
          activeDb={activeDb}
          onSelectDb={setActiveDb}
          models={models}
          activeModel={activeModel}
          onSelectModel={setActiveModel}
          onUploadFile={handleUpload}
          onConnectUrl={handleConnectUrl}
          busyLabel={busyLabel}
        />
        <div className="composer-hint">
          {!activeDb
            ? 'Add a database with + to start.'
            : !activeModel
              ? (
                <>
                  {modelNotice || 'Pick a model to start.'}{' '}
                  {modelNotice && <button type="button" className="link-btn" onClick={loadModels}>Check again</button>}
                </>
              )
            : isHero ? 'Upload a SQLite file with + or query the sample music store.' : ''}
        </div>
      </div>

      <div className="bottom-spacer" />

      {toast && <div className="toast">{toast}</div>}
    </div>
  )
}
