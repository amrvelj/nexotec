type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * KAN-1005 PR-6 (D3 = A, check 136): a job opened by an asked addition reads «Ergänzung n: <name>»
 * in the user's language; every other job reads its name. The server keeps n and the name.
 */
export function jobTitle(t: Translate, job: { name: string; additionNumber?: number | null }): string {
  return job.additionNumber != null
    ? t('serviceOrder.addition.title', { number: job.additionNumber, name: job.name })
    : job.name
}
