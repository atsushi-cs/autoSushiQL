import { useState } from 'react'
import AnswerText from './AnswerText'
import ToolLog from './ToolLog'
import ResultPanel from './ResultPanel'

export default function Message({ message, onEditResult, onNotice }) {
  const [picked, setPicked] = useState(null)

  if (message.role === 'user') {
    return (
      <div className="msg msg-user">
        <div className="msg-user-bubble">{message.content}</div>
      </div>
    )
  }

  const { results } = message
  // the last query is normally the one the answer is based on
  const shown = picked ?? results.length - 1

  return (
    <div className="msg msg-assistant">
      <ToolLog entries={message.toolEvents} streaming={message.streaming} />

      {message.error && <div className="msg-error">{message.error}</div>}
      {message.stopped && <div className="msg-note">Stopped.</div>}

      {message.answer && <AnswerText text={message.answer} />}

      {message.answer && message.grounded === false && (
        <div className="msg-note">No query was run for this answer, so it isn't based on your data.</div>
      )}

      {results.length > 0 && !message.streaming && (
        <div className="msg-result">
          {results.length > 1 && (
            <div className="result-tabs" role="group" aria-label="Query results">
              {results.map((_, i) => (
                <button
                  key={i}
                  type="button"
                  className={`pill-btn ${i === shown ? 'active' : ''}`}
                  aria-pressed={i === shown}
                  onClick={() => setPicked(i)}
                >
                  Result {i + 1}
                </button>
              ))}
            </div>
          )}
          {/* all stay mounted, so switching tabs keeps unsaved SQL and running queries */}
          {results.map((result, i) => (
            <div key={i} className="result-panel" hidden={i !== shown}>
              <ResultPanel
                result={result}
                visible={i === shown}
                databaseId={message.databaseId}
                onEdit={(edited) => onEditResult(i, edited)}
                onNotice={onNotice}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
