import { CANTON_OPTIONS } from './cantons'

const CANTONS = new Set(CANTON_OPTIONS.map((c) => c.value))
const SWISS_PLATE = /^([A-Z]{2})([1-9]\d{0,5})$/

/**
 * KAN-948: a Kontrollschild in the one spelling the register stores and prints — the canton, a
 * space, the number (1–6 digits, no leading zero): «ZH 348117» (`vehicle/services/plate.py::normalise_kontrollschild`). A plate
 * kept as typed elsewhere (a valuation's, «ZH348117», «zh-348 117») is shown the same way; a
 * value that is no Swiss plate (a foreign or trade plate) is shown as typed.
 */
export function formatPlate(raw: string): string {
  const typed = raw.trim()
  const match = SWISS_PLATE.exec(typed.toUpperCase().replace(/[\s.-]/g, ''))
  if (!match || !CANTONS.has(match[1])) return typed
  return `${match[1]} ${match[2]}`
}
