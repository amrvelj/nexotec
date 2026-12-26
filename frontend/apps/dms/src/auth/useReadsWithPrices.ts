import { useAuth } from './AuthContext'
import type { ReadModule } from '../api/types'

/** The modules the margin and its cost basis belong to: `MARGIN_FIGURE` in `app/core/permissions.py`
 * (Bestand and Verkauf) — withheld only when both are read «ohne Preise» (KAN-872 Q2). */
export const MARGIN_FIGURE_MODULES = ['stock', 'sales'] as const

/**
 * KAN-872 (ADR-348, ADR-370): whether this session reads at least one of `modules` «mit Preisen» —
 * the rule by which the server shows a private figure marked with those modules
 * (`app/core/private_figures.py`: withheld only when the reader has every module it names «ohne
 * Preise» or closed — the looser setting decides, Anto 24.12.2026). From the session's
 * `readableModules`, where the manager and platform staff read every module with prices.
 * Presentation only — whether a row is drawn at all; the API's own withholding stays the authority.
 */
export function useReadsWithPrices(...modules: ReadModule[]): boolean {
  const { readableModules } = useAuth()
  return modules.some((module) => readableModules.some((read) => read.module === module && read.withPrices))
}
