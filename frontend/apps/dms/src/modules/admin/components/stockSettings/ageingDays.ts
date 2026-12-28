/** The nightly check's default when the Betrieb set none (`DEFAULT_AGEING_ALERT_THRESHOLDS`). */
export const DEFAULT_AGEING_ALERT_DAYS = [30, 60, 90] as const

/** «14, 45 90» → [14, 45, 90]; a word that is no whole number of days, or a day named twice, is the reason it is not. */
export function parseAgeingDays(text: string): { days: number[] } | { problem: 'empty' | 'invalid' | 'repeated' } {
  const words = text.split(/[\s,;]+/).filter((w) => w !== '')
  if (words.length === 0) return { problem: 'empty' }
  if (!words.every((w) => /^\d+$/.test(w) && Number(w) >= 1)) return { problem: 'invalid' }
  const days = words.map(Number)
  if (new Set(days).size !== days.length) return { problem: 'repeated' }
  return { days: [...days].sort((a, b) => a - b) }
}
