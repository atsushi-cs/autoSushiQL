// Categorical palette slots (validated light+dark, see src/index.css for the
// hex values behind the CSS variables). Slot order is the CVD-safety mechanism:
// hues are assigned in this fixed order by column identity, never cycled.
export const SERIES_VARS = [
  'var(--series-1)',
  'var(--series-2)',
  'var(--series-3)',
  'var(--series-4)',
  'var(--series-5)',
  'var(--series-6)',
  'var(--series-7)',
  'var(--series-8)',
]

export const MAX_SERIES = SERIES_VARS.length
