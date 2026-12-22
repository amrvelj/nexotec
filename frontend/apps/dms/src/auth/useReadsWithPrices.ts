import { useAuth } from './AuthContext'
import type { ReadModule } from '../api/types'

/**
 * KAN-872 (ADR-348, ADR-370): whether this session reads every one of `modules` «mit Preisen» —
 * the rule by which the server withholds a private figure marked with those modules
 * (`app/core/permissions.py`: a figure is withheld when the reader has any module it names «ohne
 * Preise» or closed). From the session's `readableModules`, where the manager and platform staff
 * read every module with prices. Presentation only — whether a row is drawn at all; the API's
 * own withholding stays the authority.
 */
export function useReadsWithPrices(...modules: ReadModule[]): boolean {
  const { readableModules } = useAuth()
  return modules.every((module) => readableModules.some((read) => read.module === module && read.withPrices))
}
