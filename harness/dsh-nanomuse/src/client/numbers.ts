/**
 * A number for the eye: the decimal mark of the page's language (the harness keeps
 * `<html lang>` on the chosen one), `digits` places, no grouping.
 */
export function num(n: number, digits = 0): string {
  const lang = typeof document === 'undefined' ? 'en' : document.documentElement?.lang || 'en'
  try {
    return n.toLocaleString(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false })
  } catch {
    return n.toFixed(digits)
  }
}
