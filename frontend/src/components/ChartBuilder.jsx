import { useMemo, useState } from 'react'
import {
  ResponsiveContainer, BarChart, Bar, LineChart, Line, AreaChart, Area,
  XAxis, YAxis, CartesianGrid, Tooltip, LabelList,
} from 'recharts'
import { SERIES_VARS, MAX_SERIES } from '../palette'

const compactFmt = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })
const fullFmt = new Intl.NumberFormat()

function formatCompact(v) {
  return typeof v === 'number' ? compactFmt.format(v) : String(v)
}
function formatFull(v) {
  return typeof v === 'number' ? fullFmt.format(v) : String(v)
}

function isNumericValue(v) {
  if (v === null || v === '') return true // nulls don't disqualify a column
  if (typeof v === 'number') return true
  return typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))
}

// Values lead, labels follow; series keyed by a short stroke of its color.
// React inserts all of this as text nodes, so untrusted column names are safe.
function ChartTooltip({ active, payload, label }) {
  if (!active || !payload || payload.length === 0) return null
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-label">{String(label)}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="chart-tooltip-row">
          <span className="chart-tooltip-key" style={{ background: p.color || p.stroke }} />
          <span className="chart-tooltip-value">{formatFull(p.value)}</span>
          <span className="chart-tooltip-name">{p.name}</span>
        </div>
      ))}
    </div>
  )
}

const AXIS_TICK = { fontSize: 12, fill: 'var(--text-muted)' }

export default function ChartBuilder({ data }) {
  const { columns, rows } = data

  // numeric columns detected from the data; slot colors are assigned by a
  // column's position in THIS list, so toggling series never repaints survivors
  const numericColumns = useMemo(
    () => columns.filter((c, idx) => rows.length > 0 && rows.every((r) => isNumericValue(r[idx]))),
    [columns, rows],
  )
  const colorOf = (col) => SERIES_VARS[numericColumns.indexOf(col) % MAX_SERIES]

  const defaultX = columns.find((c) => !numericColumns.includes(c)) ?? columns[0]
  const defaultY = numericColumns.find((c) => c !== defaultX)

  const [chartType, setChartType] = useState('bar')
  const [xCol, setXCol] = useState(defaultX)
  const [yCols, setYCols] = useState(defaultY ? [defaultY] : [])
  const [stacked, setStacked] = useState(false)
  const [title, setTitle] = useState('')

  const chartData = useMemo(() => {
    const xIdx = columns.indexOf(xCol)
    return rows.map((row) => {
      const point = { __x: row[xIdx] === null ? '—' : String(row[xIdx]) }
      for (const y of yCols) {
        const v = row[columns.indexOf(y)]
        point[y] = v === null || v === '' ? null : Number(v)
      }
      return point
    })
  }, [columns, rows, xCol, yCols])

  const selectableY = numericColumns.filter((c) => c !== xCol)
  const activeY = yCols.filter((c) => selectableY.includes(c))

  if (numericColumns.length === 0) {
    return <div className="chart-empty">No numeric columns in this result to chart.</div>
  }

  const toggleY = (col) => {
    setYCols((prev) =>
      prev.includes(col) ? prev.filter((c) => c !== col) : [...prev, col].slice(0, MAX_SERIES),
    )
  }

  // direct value labels only when they stay sparse: single series, few bars
  const showValueLabels = chartType === 'bar' && activeY.length === 1 && chartData.length <= 12

  const xAxis = (
    <XAxis
      dataKey="__x"
      tick={AXIS_TICK}
      tickLine={false}
      axisLine={{ stroke: 'var(--axis)' }}
      tickFormatter={(v) => (String(v).length > 14 ? String(v).slice(0, 13) + '…' : String(v))}
    />
  )
  const yAxis = (
    <YAxis
      tick={{ ...AXIS_TICK, fontVariantNumeric: 'tabular-nums' }}
      tickLine={false}
      axisLine={false}
      tickFormatter={formatCompact}
      width={48}
    />
  )
  const grid = <CartesianGrid vertical={false} stroke="var(--grid)" strokeWidth={1} />

  let chart = null
  if (activeY.length > 0) {
    if (chartType === 'bar') {
      chart = (
        <BarChart data={chartData} margin={{ top: 16, right: 8, left: 0, bottom: 0 }}>
          {grid}{xAxis}{yAxis}
          <Tooltip content={<ChartTooltip />} cursor={{ fill: 'var(--hover-wash)' }} />
          {activeY.map((col, i) => (
            <Bar
              key={col}
              dataKey={col}
              name={col}
              fill={colorOf(col)}
              maxBarSize={24}
              stackId={stacked && activeY.length > 1 ? 'stack' : undefined}
              // rounded data-end, square at the baseline; interior stacked segments stay square
              radius={!stacked || i === activeY.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]}
              stroke="var(--surface-1)"
              strokeWidth={stacked && activeY.length > 1 ? 1 : 0}
            >
              {showValueLabels && (
                <LabelList dataKey={col} position="top" formatter={formatCompact}
                  style={{ fontSize: 11, fill: 'var(--text-secondary)' }} />
              )}
            </Bar>
          ))}
        </BarChart>
      )
    } else if (chartType === 'line') {
      chart = (
        <LineChart data={chartData} margin={{ top: 16, right: 8, left: 0, bottom: 0 }}>
          {grid}{xAxis}{yAxis}
          <Tooltip content={<ChartTooltip />} cursor={{ stroke: 'var(--axis)', strokeWidth: 1 }} />
          {activeY.map((col) => (
            <Line
              key={col}
              dataKey={col}
              name={col}
              stroke={colorOf(col)}
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              // ≥8px marker with a 2px surface ring so dots stay legible over lines
              dot={{ r: 4, fill: colorOf(col), stroke: 'var(--surface-1)', strokeWidth: 2 }}
              activeDot={{ r: 5, stroke: 'var(--surface-1)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      )
    } else {
      chart = (
        <AreaChart data={chartData} margin={{ top: 16, right: 8, left: 0, bottom: 0 }}>
          {grid}{xAxis}{yAxis}
          <Tooltip content={<ChartTooltip />} cursor={{ stroke: 'var(--axis)', strokeWidth: 1 }} />
          {activeY.map((col) => (
            <Area
              key={col}
              dataKey={col}
              name={col}
              stroke={colorOf(col)}
              strokeWidth={2}
              fill={colorOf(col)}
              fillOpacity={0.1}
              dot={false}
              activeDot={{ r: 5, stroke: 'var(--surface-1)', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ))}
        </AreaChart>
      )
    }
  }

  return (
    <div className="chart-builder">
      <div className="chart-controls">
        <label className="chart-control">
          <span>Type</span>
          <select value={chartType} onChange={(e) => setChartType(e.target.value)}>
            <option value="bar">Bar</option>
            <option value="line">Line</option>
            <option value="area">Area</option>
          </select>
        </label>
        <label className="chart-control">
          <span>X axis</span>
          <select value={xCol} onChange={(e) => setXCol(e.target.value)}>
            {columns.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <div className="chart-control">
          <span>Series</span>
          <div className="series-picker">
            {selectableY.map((col) => (
              <button
                key={col}
                type="button"
                className={`series-chip ${yCols.includes(col) ? 'active' : ''}`}
                onClick={() => toggleY(col)}
              >
                <span className="series-swatch" style={{ background: colorOf(col) }} />
                {col}
              </button>
            ))}
          </div>
        </div>
        {chartType === 'bar' && activeY.length > 1 && (
          <label className="chart-control checkbox">
            <input type="checkbox" checked={stacked} onChange={(e) => setStacked(e.target.checked)} />
            <span>Stacked</span>
          </label>
        )}
        <input
          className="chart-title-input"
          type="text"
          placeholder="Chart title (optional)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>

      {title && <div className="chart-title">{title}</div>}

      {activeY.length === 0 ? (
        <div className="chart-empty">Pick at least one series to plot.</div>
      ) : (
        <div className="chart-area">
          <ResponsiveContainer width="100%" height={320}>
            {chart}
          </ResponsiveContainer>
        </div>
      )}

      {activeY.length >= 2 && (
        <div className="chart-legend">
          {activeY.map((col) => (
            <span key={col} className="chart-legend-item">
              <span
                className={chartType === 'line' ? 'legend-key-line' : 'legend-key-rect'}
                style={{ background: colorOf(col) }}
              />
              {col}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
