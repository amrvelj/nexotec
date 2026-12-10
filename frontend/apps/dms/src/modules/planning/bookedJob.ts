import type { TFunction } from 'i18next'

/**
 * KAN-1104 (ADR-332): the job of a work booking as the planner names it. An addition job
 * «Ergänzung n» arrives with its plain label and its number; the title is composed here, in the
 * user's language, and never stored. Any other job reads its label. `planner.booking.additionJob`
 * says what Aftersales' `serviceOrder.addition.title` says, in every language: change both together
 * (planning must not read Aftersales' texts).
 */
export function bookedJobTitle(t: TFunction, job: { label: string; additionNumber?: number | null }): string {
  return job.additionNumber != null ? t('planner.booking.additionJob', { number: job.additionNumber, name: job.label }) : job.label
}
