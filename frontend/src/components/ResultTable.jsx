// The table view is always shown with results — it doubles as the accessibility
// fallback the chart relies on (every charted value stays reachable as text).
export default function ResultTable({ data }) {
  const { columns, rows, row_count: rowCount } = data
  return (
    <div className="result-table-wrap">
      <div className="result-table-scroll">
        <table className="result-table">
          <thead>
            <tr>
              {columns.map((c) => <th key={c}>{c}</th>)}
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
        {rowCount} {rowCount === 1 ? 'row' : 'rows'}
        {rows.length < rowCount ? ` (showing first ${rows.length})` : ''}
      </div>
    </div>
  )
}
