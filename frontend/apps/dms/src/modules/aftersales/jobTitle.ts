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

/**
 * KAN-1104: the same title from a read that names the job flat (`jobName`, `jobAdditionNumber`):
 * the phone's job, card and clock, and the times on «Abschluss».
 */
export function jobTitleOf(t: Translate, read: { jobName: string; jobAdditionNumber?: number | null }): string {
  return jobTitle(t, { name: read.jobName, additionNumber: read.jobAdditionNumber })
}
