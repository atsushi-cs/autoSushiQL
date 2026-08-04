import { useState } from 'react'
import ToolLog from './ToolLog'
import ResultTable from './ResultTable'
import ChartBuilder from './ChartBuilder'

export default function Message({ message }) {
  const [showChart, setShowChart] = useState(false)

  if (message.role === 'user') {
    return (
      <div className="msg msg-user">
        <div className="msg-user-bubble">{message.content}</div>
      </div>
    )
  }

  const hasData = message.data && message.data.rows.length > 0

  return (
    <div className="msg msg-assistant">
      <ToolLog entries={message.toolEvents} streaming={message.streaming} />

      {message.error && <div className="msg-error">{message.error}</div>}

      {message.answer && <div className="msg-answer">{message.answer}</div>}

      {hasData && !message.streaming && (
        <div className="msg-result">
          <ResultTable data={message.data} />
          <button
            type="button"
            className={`chart-toggle ${showChart ? 'active' : ''}`}
            onClick={() => setShowChart(!showChart)}
          >
            {showChart ? 'Hide chart' : 'Generate chart'}
          </button>
          {showChart && <ChartBuilder data={message.data} />}
        </div>
      )}
    </div>
  )
}
