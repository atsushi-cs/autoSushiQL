// The table view is always shown with results — it doubles as the accessibility
// fallback the chart relies on (every charted value stays reachable as text).
export default function ResultTable({ data }) {
  const { columns, rows, truncated } = data
  return (
    <div className="result-table-wrap">
      <div className="result-table-scroll">
        <table className="result-table">
          <thead>
            <tr>
              {columns.map((c, j) => <th key={j}>{c}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j} className={typeof cell === 'number' ? 'num' : ''}>
                    {cell === null ? '—' : String(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="result-table-meta">
        {truncated
          ? `First ${rows.length} rows (there are more)`
          : `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`}
      </div>
    </div>
  )
}
